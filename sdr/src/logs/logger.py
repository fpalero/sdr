import importlib
import inspect
import functools
import os
import sys
import threading
import time
from pathlib import Path
import logging

# No basicConfig here: importing a module must not reconfigure logging for the whole
# process. The entry point (run.py) calls configure() instead.
logger = logging.getLogger(__name__)

# Longest repr we are willing to put in a log line. IQ captures and PRN tables are
# huge, so anything array-like is summarised by shape instead of printed.
_MAX_REPR = 120

# Column widths for the location fields, so Entering/Exiting lines stack into
# readable columns instead of ragged text. Long names simply overflow their column.
_MODULE_WIDTH = 16
_FILE_WIDTH = 14

# One indent step per level of nesting, so a call tree reads as a tree.
_INDENT = "  "

# Call depth is per-thread: two threads interleaving their lines would otherwise
# indent each other's calls.
_call_state = threading.local()


_GREEN = "\033[32m"
_DIM = "\033[2m"
_RED = "\033[31m"
_RESET = "\033[0m"


class LifecycleFormatter(logging.Formatter):
    """Renders log_lifecycle records as aligned columns; other records stay plain.

    The layout lives here rather than in the f-strings of the decorator so it can be
    changed in one place, and so the fields stay available as record attributes for
    any other handler (a JSON one, for instance) to consume structurally.
    """

    # Layout for ordinary (non-lifecycle) records; lifecycle lines carry their own
    # timing, so a timestamp on every one of them would only add noise.
    PLAIN_FORMAT = "%(asctime)s - %(levelname)s - %(message)s"

    def __init__(self, use_color=False, fmt=None):
        super().__init__(fmt or self.PLAIN_FORMAT)
        self.use_color = use_color

    def format(self, record):
        verb = getattr(record, "lifecycle_verb", None)
        if verb is None:
            # Not a lifecycle line (warnings from auto_decorate, app logs, ...).
            return super().format(record)

        if self.use_color:
            if getattr(record, "lifecycle_failed", False):
                colour = _RED
            elif verb == "Entering":
                colour = _GREEN
            else:
                colour = _DIM
            verb_text = f"{colour}{verb:<8}{_RESET}"
        else:
            verb_text = f"{verb:<8}"

        elapsed = getattr(record, "lifecycle_elapsed", None)
        timing = f"  [{elapsed * 1e3:.3f} ms]" if elapsed is not None else ""

        # getattr, not attribute access: these are injected via `extra`, so a static
        # checker has no way to know LogRecord carries them.
        module_name = getattr(record, "lifecycle_module", "-")
        file_name = getattr(record, "lifecycle_file", "-")
        function_name = getattr(record, "lifecycle_function", "-")

        # A no-argument call has an empty payload; "()" reads better than a dangling arrow.
        payload = record.getMessage() or "()"

        return (
            f"{_INDENT * getattr(record, 'lifecycle_depth', 0)}{verb_text} "
            f"Module: {module_name:<{_MODULE_WIDTH}} "
            f"File: {file_name:<{_FILE_WIDTH}} "
            f"Function: {function_name} -> {payload}{timing}"
        )


def configure(level=logging.DEBUG, stream=None, color=None):
    """Installs the lifecycle formatter on the root logger. Call once, from the entry point."""

    stream = sys.stderr if stream is None else stream
    if color is None:
        # NO_COLOR is the de-facto standard opt-out; a redirected stream is not a terminal.
        color = hasattr(stream, "isatty") and stream.isatty() and "NO_COLOR" not in os.environ

    handler = logging.StreamHandler(stream)
    handler.setFormatter(LifecycleFormatter(use_color=color))

    root = logging.getLogger()
    root.handlers.clear()  # replace, so repeated calls cannot double every line
    root.addHandler(handler)
    root.setLevel(level)
    return handler


def describe(value):
    """Short, log-safe description of a value: never dumps a whole array."""

    # Duck-typed instead of importing numpy: works for ndarray, memmap and
    # anything else exposing the array interface, with no hard dependency.
    shape = getattr(value, "shape", None)
    if shape is not None and getattr(value, "dtype", None) is not None:
        return f"{type(value).__name__}(shape={tuple(shape)}, dtype={value.dtype})"

    if isinstance(value, (bytes, bytearray, memoryview)):
        return f"{type(value).__name__}({len(value)} bytes)"

    if isinstance(value, (list, tuple, set, dict)) and len(value) > 10:
        return f"{type(value).__name__}(len={len(value)})"

    try:
        text = repr(value)
    except Exception:  # a broken __repr__ must not break the call being logged
        return f"<unrepresentable {type(value).__name__}>"

    if len(text) > _MAX_REPR:
        return f"{text[:_MAX_REPR]}... (truncated, {len(text)} chars)"
    return text


def _format_args(signature, args, kwargs):
    """Render the call arguments as `name=value`, falling back to positions."""

    if signature is not None:
        try:
            bound = signature.bind_partial(*args, **kwargs)
            return ", ".join(f"{name}={describe(value)}" for name, value in bound.arguments.items())
        except TypeError:
            # Mismatched call: let the wrapped function raise the real error.
            pass

    return ", ".join(
        [describe(value) for value in args]
        + [f"{name}={describe(value)}" for name, value in kwargs.items()]
    )


def log_lifecycle(func):
    """Logs entry (with arguments) and exit (with return value), even on error."""

    try:
        signature = inspect.signature(func)
    except (TypeError, ValueError):
        signature = None

    # Where the function lives, resolved once at decoration time: the same name can
    # be defined in several modules, so the bare __name__ is ambiguous in a log line.
    # The dotted module is split into package + file so each log line carries them as
    # labelled fields. __qualname__ keeps the owning class for methods.
    module_path = func.__module__ or ""
    package_name, _, file_name = module_path.rpartition(".")
    location = {
        "lifecycle_module": package_name or "-",
        "lifecycle_file": file_name or "-",
        "lifecycle_function": func.__qualname__,
    }

    # Log under the decorated function's own module, so DEBUG can be enabled for
    # sdr.src.acq while sdr.src.codes stays quiet.
    func_logger = logging.getLogger(module_path or __name__)

    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        debug = func_logger.isEnabledFor(logging.DEBUG)

        # Tracked unconditionally: depth must stay correct even across calls whose
        # own logger is silent, otherwise the indentation of enabled calls drifts.
        depth = getattr(_call_state, "depth", 0)
        if debug:
            # Only pay for describing arguments when the line will be emitted.
            func_logger.debug(
                _format_args(signature, args, kwargs),
                extra={**location, "lifecycle_verb": "Entering", "lifecycle_depth": depth},
            )

        _call_state.depth = depth + 1
        started = time.perf_counter()
        try:
            result = func(*args, **kwargs)
        except BaseException as error:
            if debug:
                func_logger.debug(
                    f"{type(error).__name__}: {error}",
                    extra={
                        **location,
                        "lifecycle_verb": "Exiting",
                        "lifecycle_depth": depth,
                        "lifecycle_failed": True,
                        "lifecycle_elapsed": time.perf_counter() - started,
                    },
                )
            raise
        finally:
            _call_state.depth = depth

        if debug:
            func_logger.debug(
                describe(result),
                extra={
                    **location,
                    "lifecycle_verb": "Exiting",
                    "lifecycle_depth": depth,
                    "lifecycle_elapsed": time.perf_counter() - started,
                },
            )
        return result

    wrapper.__log_lifecycle__ = True
    return wrapper

# Import prefix shared by every project module. __package__ is "sdr.src.logs", so
# dropping the last component gives "sdr.src". Keep the path and the dotted name
# derived from this single value so they can never drift apart if logger.py moves.
_PACKAGE = __package__ or __name__.rsplit(".", 1)[0]
PACKAGE_ROOT = _PACKAGE.rsplit(".", 1)[0]

# Filesystem directory that PACKAGE_ROOT maps to: walk up one level per package
# component we dropped. Resolved from __file__, never hardcoded, so the project
# works from any checkout location.
PROJECT_ROOT = Path(__file__).resolve().parents[_PACKAGE.count(".") - PACKAGE_ROOT.count(".")]

def auto_decorate_my_code_only():
    """Imports every module in this project and wraps their functions with log_lifecycle.

    Must be called *after* the caller's own module is fully imported, otherwise the
    caller's functions do not exist yet and cannot be wrapped.
    """

    # 1. Gather all Python files in the project, as importable dotted names.
    local_module_names = []
    for file_path in sorted(PROJECT_ROOT.rglob("*.py")):
        # Skip this logging utility (decorating it would recurse), dunder files,
        # and anything inside a virtual environment.
        if (
            file_path.stem in ("logger", "run")
            or file_path.stem.startswith("_")
            or ".venv" in file_path.parts
            or ".pixi" in file_path.parts
        ):
            continue

        relative_path = file_path.relative_to(PROJECT_ROOT)
        local_module_names.append(
            f"{PACKAGE_ROOT}." + ".".join(relative_path.with_suffix("").parts)
        )

    # 2. Import everything FIRST. Patching as we go would leave any module that
    #    already did `from x import y` holding an unwrapped reference.
    modules = []
    for module_name in local_module_names:
        try:
            modules.append(importlib.import_module(module_name))
        except Exception:
            # Report instead of swallowing: a silent except here hides typos in the
            # dotted names and makes the whole decorator look like a no-op.
            logger.warning(f"log_lifecycle: could not import {module_name}", exc_info=True)

    # Include the calling module (e.g. run.py) so its own functions get wrapped too.
    caller_module = inspect.getmodule(inspect.stack()[1].frame)
    if caller_module is not None and caller_module not in modules:
        modules.append(caller_module)

    # 3. Patch every module now that all imports are settled.
    for module in modules:
        if not getattr(module, "__file__", None):
            continue

        # Wrap any function defined anywhere in this project, not just in this
        # module. That covers names pulled in via `from x import y`, which hold a
        # separate reference that setattr on the defining module would never reach.
        for name, obj in inspect.getmembers(module, inspect.isfunction):
            if not obj.__module__ or not obj.__module__.startswith(PACKAGE_ROOT):
                continue
            if getattr(obj, "__log_lifecycle__", False):
                continue
            setattr(module, name, log_lifecycle(obj))

        logger.debug(f"log_lifecycle: applied to {module.__name__}")