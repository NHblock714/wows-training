"""Refresh distributable public ship references without changing user settings."""
import argparse
from copy import deepcopy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT/'src'))
from wows_training.career_service import load_references,_bundled_application_id,_fetch_expected,_expected_data
from wows_training.credential_store import SecretStore
from wows_training.public_stats import PublicStatsClient
from wows_training.runtime_bundle import load_bundle
from wows_training.ship_traits import LATEST_SHIP_BUILD


def write(path,value):
    path.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+'\n',encoding='utf8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--audit-dir', type=Path, default=ROOT/'artifacts'/f'career-update-{LATEST_SHIP_BUILD}')
    args = parser.parse_args()
    base=ROOT/'career_data';refs=load_references();now=datetime.now(timezone.utc).isoformat()
    # Read only the existing encrypted credential. No user preference is changed.
    key=_bundled_application_id() or SecretStore(Path.home()/'Documents'/'WOWSTraining').get('wg_application_id')
    if not key:raise RuntimeError('Existing encrypted Application ID is required')
    client=PublicStatsClient(key,enabled=True,max_results=1000)
    info=client.encyclopedia_info('asia')
    if info['status']!='ok':raise RuntimeError('Official encyclopedia information request failed')
    languages=info['data'].get('languages') or {};language=next((lang for lang in ('zh-cn','zh','zh-tw','en') if lang in languages),'en')
    encyclopedia=client.encyclopedia('asia',language,progress=lambda s:print(s,flush=True))
    if encyclopedia['status']!='ok':raise RuntimeError('Official ship directory request failed')
    expected=_expected_data(_fetch_expected(None));catalog=load_bundle().ship_catalog()
    oldrefs=refs
    oldency=oldrefs['encyclopedia'];oldexpected=oldrefs['expected'];newency=encyclopedia['data']['ships']
    art=args.audit_dir;art.mkdir(parents=True,exist_ok=True)
    audit={'fetched_at_utc':now,'local_client':LATEST_SHIP_BUILD,'public_api_game_version':info['data']['game_version'],
        'language':language,'old_encyclopedia_count':len(oldency),'official_encyclopedia_count':len(newency),'local_ship_count':len(catalog),
        'old_expected_count':len(oldexpected),'current_expected_count':len(expected),
        'added_official_ids':sorted(set(newency)-set(oldency)),
        'added_expected_ids':sorted(set(expected)-set(oldexpected)),
        'local_only_ids':sorted(set(catalog)-set(newency)),
        'new_local_since_old_ids':sorted(set(catalog)-set(oldency)),
        'official_source':encyclopedia['source'],'encyclopedia_info':info['data'],'credentials_logged':False,'settings_changed':False}
    write(art/'reference-audit.json',audit)
    legacy=base/'legacy_references.json'
    if not legacy.exists():write(legacy,{key:deepcopy(refs[key]) for key in ('expected','encyclopedia','benchmarks','metadata')})
    write(base/'encyclopedia.json',newency);write(base/'expected.json',expected)
    metadata=deepcopy(refs['metadata']);metadata['schema_version']=2;metadata['status']='current_public_reference_with_local_client_fallback'
    if 'legacy_sources' not in metadata:metadata['legacy_sources']=metadata.pop('sources',{})
    metadata.update(encyclopedia_reference={'provider':'Wargaming','url':encyclopedia['source']['url'],'region':'asia','language':language,
        'game_version':info['data']['game_version'],'time_kind':'fetched_at_utc','timestamp':now,'fetched_at_utc':now,
        'records':len(newency),'scope':'Public metadata version does not extend supported replay versions.'},
        expected_reference={'provider':'wows-numbers','url':'https://api.wows-numbers.com/personal/rating/expected/json/',
            'time_kind':'fetched_at_utc','timestamp':now,'fetched_at_utc':now,'records':len(expected)},
        local_reference={'version':LATEST_SHIP_BUILD,'ships':len(catalog),'scope':'Local client metadata supplements missing official ships; no inferred PR.'})
    metadata['sources']={'encyclopedia.json':deepcopy(metadata['encyclopedia_reference']),
        'expected.json':deepcopy(metadata['expected_reference']),'benchmarks.json':deepcopy(metadata['legacy_sources'].get('benchmarks.json',{}))}
    for name in ('expected.json','encyclopedia.json','benchmarks.json','legacy_references.json'):
        metadata['files'][name]=hashlib.sha256((base/name).read_bytes()).hexdigest()
    metadata['scope']='Public ship references only. Historical career snapshots retain their original rating baseline; no personal caches or credentials.'
    write(base/'metadata.json',metadata)
    print(json.dumps({k:audit[k] for k in ('local_client','public_api_game_version','language','old_encyclopedia_count','official_encyclopedia_count','local_ship_count','old_expected_count','current_expected_count')},ensure_ascii=True))


if __name__=='__main__':main()
