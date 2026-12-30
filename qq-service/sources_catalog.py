"""Department / source catalog for student subscriptions and admin filters."""
from __future__ import annotations

import ast
import sqlite3
from contextlib import closing
from pathlib import Path

DEFAULT_SOURCES = [
    {'key': 'jrjm', 'name': '金融与经贸学院', 'kind': '学院'},
    {'key': 'cs', 'name': '财税学院', 'kind': '学院'},
    {'key': 'gs', 'name': '工商管理学院', 'kind': '学院'},
    {'key': 'kj', 'name': '会计学院', 'kind': '学院'},
    {'key': 'info', 'name': '信息与人工智能学院', 'kind': '学院'},
    {'key': 'fs', 'name': '法律与社会工作/马克思主义学院', 'kind': '学院'},
    {'key': 'rw', 'name': '文化传播与设计学院', 'kind': '学院'},
    {'key': 'wy', 'name': '外国语学院', 'kind': '学院'},
    {'key': 'cyxy', 'name': '创业学院', 'kind': '学院'},
    {'key': 'jxjy', 'name': '继续教育学院', 'kind': '学院'},
    {'key': 'tyzx', 'name': '体育部', 'kind': '学院'},
    {'key': 'jw', 'name': '教务管理部', 'kind': '部门'},
    {'key': 'xg', 'name': '学生工作部', 'kind': '部门'},
    {'key': 'rlzyb', 'name': '人力资源部', 'kind': '部门'},
    {'key': 'dyb', 'name': '党院办/工会', 'kind': '部门'},
    {'key': 'gqt', 'name': '团委', 'kind': '部门'},
    {'key': 'jfy', 'name': '社会合作部/经社院', 'kind': '部门'},
    {'key': 'swb', 'name': '后勤基建部', 'kind': '部门'},
    {'key': 'abb', 'name': '安全保卫部', 'kind': '部门'},
    {'key': 'lib', 'name': '图书馆', 'kind': '部门'},
    {'key': 'it', 'name': '信息技术部', 'kind': '部门'},
    {'key': 'jy', 'name': '就业指导中心', 'kind': '部门'},
]


def load_crawler_sources(root: Path) -> list[dict]:
    """Safely extract SOURCES definitions from crawler/sources.py without executing side effects."""
    path = Path(root) / 'crawler' / 'sources.py'
    if not path.is_file():
        return [dict(item) for item in DEFAULT_SOURCES]
    try:
        tree = ast.parse(path.read_text(encoding='utf-8'))
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                isinstance(target, ast.Name) and target.id == 'SOURCES' for target in node.targets
            ):
                raw = ast.literal_eval(node.value)
                if isinstance(raw, list) and raw:
                    items = []
                    seen = set()
                    for entry in raw:
                        if not isinstance(entry, dict):
                            continue
                        name = str(entry.get('name') or '').strip()
                        if not name or name in seen:
                            continue
                        seen.add(name)
                        items.append({
                            'key': str(entry.get('key') or ''),
                            'name': name,
                            'kind': str(entry.get('kind') or '部门'),
                        })
                    if items:
                        return items
    except (OSError, SyntaxError, ValueError):
        pass
    return [dict(item) for item in DEFAULT_SOURCES]


def catalog_with_counts(root: Path, radar_db: Path) -> list[dict]:
    """Return ordered departments/colleges merged with notice counts from radar.db."""
    catalog = load_crawler_sources(root)
    by_name = {item['name']: {**item, 'count': 0} for item in catalog}
    counts: dict[str, int] = {}
    if radar_db and Path(radar_db).is_file():
        try:
            with closing(sqlite3.connect(f'file:{Path(radar_db).as_posix()}?mode=ro', uri=True)) as db:
                for name, count in db.execute(
                    "SELECT source_name, COUNT(*) FROM items WHERE COALESCE(source_name,'')<>'' GROUP BY source_name"
                ):
                    counts[str(name)] = int(count)
        except sqlite3.Error:
            pass
    for name, count in counts.items():
        if name in by_name:
            by_name[name]['count'] = count
        else:
            by_name[name] = {'key': '', 'name': name, 'kind': '其他部门', 'count': count}
    return list(by_name.values())
