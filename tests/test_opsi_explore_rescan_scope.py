from tests.alas_test_source import patched_alas_root
import ast
from pathlib import Path
from types import SimpleNamespace
import pytest

@pytest.mark.parametrize('explore,empty,rescan,skip', [
    (True,True,True,False),(False,True,True,True),
    (False,False,True,False),(True,True,False,False)])
def test_original_alas_explore_keeps_full_map_rescan(explore,empty,rescan,skip):
    source=patched_alas_root() / 'module/os/map.py'
    if not source.exists():pytest.skip('materialized ALAS absent')
    tree=ast.parse(source.read_text(encoding='utf-8'))
    # The archive exit also inspects semantic_empty. Select the sole branch
    # that protects Explore's full rescan, independent of AST traversal order.
    node, = (n for n in ast.walk(tree) if isinstance(n, ast.If)
             and any(isinstance(child, ast.Name) and child.id == 'semantic_empty'
                     for child in ast.walk(n.test))
             and any(isinstance(child, ast.Attribute) and child.attr == 'is_in_task_explore'
                     for child in ast.walk(n.test)))
    assert eval(compile(ast.Expression(node.test),str(source),'eval'),
        {'self':SimpleNamespace(is_in_task_explore=explore),'semantic_empty':empty,'rescan':rescan}) is skip
