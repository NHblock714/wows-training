"""Refresh the offline Tier X torpedo-belt percentages from the official ASIA encyclopedia."""
import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
PACKAGE = ROOT / 'src/wows_training'
sys.path.insert(0, str(ROOT / 'src'))
from wows_training.public_stats import REGIONS, _http_json

ENDPOINT = REGIONS['asia'] + '/wows/encyclopedia/ships/'
FIELD = 'default_profile.armour.flood_damage'


def fetch(application_id):
    roster = json.loads((PACKAGE / 'duel_hull_metadata.json').read_bytes())
    expected = {h['ship_id'] for h in roster.values()}
    protection = dict.fromkeys(sorted(expected))
    page = 1
    while True:
        params = dict(application_id=application_id, fields='ship_id,tier,' + FIELD, limit=100, page_no=page)
        response = _http_json(ENDPOINT, params, 20, None)
        if response.get('status') != 'ok' or not isinstance(response.get('data'), dict):
            raise ValueError(f'Official encyclopedia page {page} failed')
        for ship_id, row in response['data'].items():
            if ship_id not in expected or row.get('tier') != 10:
                continue
            value = ((row.get('default_profile') or {}).get('armour') or {}).get('flood_damage')
            if value is not None and (type(value) not in (int, float) or not 0 <= value <= 100):
                raise ValueError(f'Invalid torpedo protection for {ship_id}')
            protection[ship_id] = value
        total = response['meta']['page_total']
        if not 1 <= page <= total <= 100:
            raise ValueError('Invalid encyclopedia page count')
        if page == total:
            break
        page += 1
    if not any(value for value in protection.values()):
        raise ValueError('Encyclopedia returned no measured torpedo protection')
    return dict(source=ENDPOINT, field=FIELD, fetched_utc=datetime.now(timezone.utc).date().isoformat(),
                ships=protection)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--wg-config', type=Path, default=ROOT / 'career_data/wg-public.json')
    parser.add_argument('--output', type=Path, default=PACKAGE / 'duel_torpedo_protection.json')
    args = parser.parse_args()
    data = fetch(json.loads(args.wg_config.read_bytes())['application_id'])
    args.output.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf8')
    print('Published hull values:', sum(v is not None for v in data['ships'].values()), '/', len(data['ships']))
