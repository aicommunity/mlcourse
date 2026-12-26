"""Aggregate local course feedback without exporting any text or participant identifiers."""
from collections import Counter
import argparse
import json
from pathlib import Path

from mlcourse.journal_analysis import scan


def summarize(files):
    files=list(files)
    counts = Counter()
    sessions = {}
    events = 0
    lines = 0
    for path in files:
        try:
            with Path(path).open('rb') as stream:
                lines += sum(1 for _ in stream)
        except OSError:
            pass  # scan records unreadable files in its quality counters.
    for row in scan(files, counts):
        events += 1
        key = (row.get('learner'), row['run'])
        session = sessions.setdefault(key, dict(versions=set(), start=False, stop=False))
        if row.get('version'):
            session['versions'].add(row['version'])
        if row['kind'] in ('start','stop'):
            session[row['kind']] = True
    aggregate = Counter()
    for data in sessions.values():
        versions = sorted(data['versions'])
        version = ', '.join(versions) if versions else 'unknown'
        completeness = ('complete' if data['start'] and data['stop'] else
                        'no-start' if data['stop'] else 'no-stop' if data['start'] else 'fragment')
        aggregate[version,completeness] += 1
    return dict(files=len(files), lines=lines, events=events, runs=len(sessions), quality=dict(counts),
                groups=[dict(version=v, state=s, runs=n) for (v,s),n in sorted(aggregate.items())])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('files', nargs='+', type=Path)
    print(json.dumps(summarize(parser.parse_args().files),ensure_ascii=False,indent=2))
