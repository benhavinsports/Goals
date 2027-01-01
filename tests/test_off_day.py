import json
import os
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from textwrap import dedent
from unittest import TestCase
from unittest.mock import patch
from zoneinfo import ZoneInfo

from unrestricted.run_from_nhl import main, off_day

WORKFLOWS = Path(__file__).resolve().parents[1] / '.github/workflows'


def execute(name, marker):
    source = (WORKFLOWS / (name + '.yml')).read_text()
    blocks = [part.split('\n          PY')[0] for part in source.split("<<'PY'\n")[1:]]
    block, = [part for part in blocks if marker in part]
    exec(dedent(block), {})


class OffDayTests(TestCase):
    def setUp(self):
        self.day = datetime.now(ZoneInfo('America/New_York')).date().isoformat()
        self.capture = dict(date=self.day, official_schedule=[], scheduled_game_ids=[],
                            observed_at=self.day + 'T15:00:00Z')

    def test_not_an_empty_schedule(self):
        for change in (dict(date='invalid'), dict(official_schedule=None),
                       dict(official_schedule=[{}]), dict(scheduled_game_ids=['1'])):
            self.assertIsNone(off_day(dict(self.capture, **change), self.day, {}))

    def test_publication_without_issuing(self):
        result = off_day(self.capture, self.day, {})
        previous = Path.cwd()
        with TemporaryDirectory() as temp, patch.dict(os.environ, GITHUB_OUTPUT='outputs',
                SOURCE_COMMIT='test', SOURCE_RUN='1', SOURCE_TRIGGER='schedule', SOURCE_ARTIFACT_RECEIPT='{}'):
            try:
                os.chdir(temp)
                with patch("unrestricted.run_from_nhl.collect", return_value=self.capture), \
                        patch("unrestricted.run_from_nhl.verify_runner", return_value={}), \
                        patch("sys.argv", ["runner", self.day, "--apply-goal-scorer-dna", "--output", "run.json"]):
                    main()
                self.assertEqual(json.loads(Path("run.json").read_text()), result)
                for folder in ('isolated-results', 'native-result'):
                    Path(folder).mkdir()
                    Path(folder, 'test.json').write_text(json.dumps(result))
                execute('live-execution', 'files = list(Path("isolated-results")')
                self.assertIn('full_slate=false', Path('outputs').read_text())
                execute('deploy-pages', "files = list(Path('native-result')")
                execute('deploy-pages', 'cards = []')
                data = json.loads(Path('site/data/unrestricted-core.json').read_text())
                self.assertEqual(data['stage'], 'NO GAMES SCHEDULED')
                self.assertEqual(data['core'], [])
                self.assertFalse(data['verified'])
                self.assertFalse(list(Path('unrestricted/cards').glob('*.json')))
            finally:
                os.chdir(previous)
