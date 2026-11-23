"""Replay ONE frozen pregame ZIP through old and repaired checkouts.

Never mutate the source archive, source SQLite, original cards, or the
production site. Runs selection first for both engines; postgame grading
is a separate optional step against official FINAL NHL boxscores.

Usage:
  python scripts/replay_frozen_archive_pair.py archive.zip /path/to/old /path/to/repaired out --grade
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import zipfile


def _extract_verified_archive(archive: Path, dest: Path):
    with zipfile.ZipFile(archive) as z:
        for entry in z.infolist():
            p=Path(entry.filename)
            if p.is_absolute() or '..' in p.parts or p.parts[0]=='.git':
                raise ValueError('Untrusted archive path')
        z.extractall(dest)
    manifest = dest / 'manifest.json'
    if not manifest.exists():
        raise ValueError('Frozen archive missing manifest')
    payload = json.loads(manifest.read_text(encoding='utf-8'))
    if (payload.get('start') != payload.get('end') or
        payload.get('stage') not in ('PROJECTED','CONFIRMED') or
        payload.get('start') not in (payload.get('slates') or {})):
        raise ValueError('Not an identified single pregame slate bundle')
    return manifest


def _run(checkout: Path, manifest: Path, destination: Path,
         label: str, grade_after_final: bool):
    if not (checkout / 'scripts/replay_historical_season.py').is_file():
        raise ValueError(f'{label} missing original historical replay executable')
    selection = destination / (label + '_selections.jsonl')
    grades = destination / (label + '_official_grades.jsonl')
    args=[sys.executable,'-m','scripts.replay_historical_season',
          str(manifest),str(selection)]
    if grade_after_final:
        args += ['--grades',str(grades)]
    env=dict(os.environ)
    env['PYTHONPATH']=str(checkout)
    completed=subprocess.run(args,cwd=checkout,env=env,check=False,
                             capture_output=True,text=True)
    report={'checkout':str(checkout),'exitCode':completed.returncode,
            'selectionLedger':str(selection) if selection.is_file() else None,
            'officialGradeLedger':str(grades) if grades.is_file() else None,
            'stdoutTail':completed.stdout[-1700:],
            'stderrTail':completed.stderr[-1700:]}
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('frozen_archive',type=Path)
    parser.add_argument('old_checkout',type=Path)
    parser.add_argument('repaired_checkout',type=Path)
    parser.add_argument('output_dir',type=Path)
    parser.add_argument('--grade',action='store_true',
                        help='ONLY after all scored games are official FINAL')
    a=parser.parse_args()
    output=a.output_dir.resolve()
    output.mkdir(parents=True,exist_ok=True)
    old=a.old_checkout.resolve()
    repaired=a.repaired_checkout.resolve()
    with tempfile.TemporaryDirectory(prefix='nhl-source-verified-replay-') as td:
        manifest=_extract_verified_archive(a.frozen_archive.resolve(),Path(td))
        runs={label:_run(checkout,manifest,output,label,a.grade)
              for label,checkout in (('old',old),('repaired',repaired))}
    summary={'sourceArchive':str(a.frozen_archive.resolve()),
             'actualIdenticalArchiveUsedByBothEngines':True,
             'officialPostgameGradingAttempted':a.grade,
             'runs':runs,'resultsAreNotWinsWithoutVerifiedOfficialGrades':True}
    if a.grade and all(x['officialGradeLedger'] for x in runs.values()):
        comparator=repaired/'scripts/compare_frozen_core_replays.py'
        if not comparator.exists():
            raise ValueError('Repaired checkout missing paired official comparator')
        args=[sys.executable,str(comparator),
              runs['old']['selectionLedger'],runs['old']['officialGradeLedger'],
              runs['repaired']['selectionLedger'],
              runs['repaired']['officialGradeLedger'],
              str(output/'paired_core_performance.json')]
        check=subprocess.run(args,cwd=repaired,check=False,capture_output=True,text=True)
        summary['officialComparisonExitCode']=check.returncode
        summary['officialComparisonStdout']=check.stdout[-1700:]
        if (output/'paired_core_performance.json').is_file():
            summary['officialComparison']=json.loads(
                (output/'paired_core_performance.json').read_text())
    (output/'paired_replay_manifest.json').write_text(
        json.dumps(summary,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(summary,indent=2))
    return 0 if (summary.get('officialComparison') or {}).get(
        'independentlyOfficiallyGradedPairs',0)>0 else 2


if __name__=='__main__':
    raise SystemExit(main())
