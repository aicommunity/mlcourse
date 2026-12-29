"""Load a single job's solution in the checker process."""
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path
import sys


def completion_file(check_file):
    """Keep the per-run signal distinct from files produced by exercises."""
    folder = Path(check_file).parent
    return folder / f'.mlcourse-{folder.name}.done'


def load_solve(check_file):
    # check.py and solution.py are saved together. Keep the interpreter's
    # safe-path setting and never add the job directory to sys.path.
    path = Path(check_file).resolve().with_name('solution.py')
    spec = spec_from_file_location('solution', path)
    if spec is None or spec.loader is None:
        raise ImportError(f'Cannot load {path}')
    module = module_from_spec(spec)
    # Match normal import semantics for dataclasses and self-imports.
    sys.modules[spec.name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        sys.modules.pop(spec.name, None)
        raise
    return module.solve


def checker_script(checks):
    """Run the same checks that can also be evaluated with a supplied solve."""
    return ('from mlcourse.submission import load_solve\n'
            'solve = load_solve(__file__)\n' + checks)
