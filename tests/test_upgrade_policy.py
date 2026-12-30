import json
import pytest

from mlcourse.server import Service
from mlcourse import __version__
from tools.check_upgrade import editions,inventory,validate
from tools.review_summary import summarize


def test_retake_decisions():
    versions = editions()
    historical, previous, current = (versions[v] for v in ('0.0.1','0.0.2','0.0.3'))
    assert len(current) == len(previous) == len(historical) == 134
    assert {k for k in previous if previous[k]!=historical[k]} == {
        '00.01','00.02','00.03','00.04','01.09','02.08','03.05','08.06','P.12'}
    assert {k for k in current if current[k]!=previous[k]} == {
        '01.09','02.08','03.08','04.05','11.09','11.10','P.02'}
    actual = inventory()
    validate(actual,'working')
    assert versions['0.0.4'] == current
    assert versions['0.0.5'] == versions['0.0.4']
    assert versions['working'] == versions[__version__] == versions['0.0.5']
    for change in (['unexpected','topic'],[actual['01.02'][0],'new-topic']):
        with pytest.raises(ValueError,match=r'01\.02'):
            validate({**actual,'01.02':change},'working')
    with pytest.raises(ValueError,match=r'01\.03'):
        validate({k:v for k,v in actual.items() if k!='01.03'},'working')


def test_archive_is_read_only_scoped_and_excluded_from_report(tmp_path):
    service = Service(tmp_path)
    try:
        db = service.store
        a = db.attempt('01.09')
        db.draft(a,dict(db.draft(a),draft={'editor':{'text':'privateCode'},'answers':{'a':'privateAnswer'}}))
        with db.db() as tx:
            tx.execute("UPDATE attempts SET revision='legacy',phase=3 WHERE id=?",(a['id'],))
        assert db.progress()['01.09']==-1
        # A stale tab must not create a new attempt just by requesting the archive.
        with pytest.raises(ValueError):
            service.api('previous_edition',dict(unit='01.09',aid=a['id'],previous=a['id']))
        with db.db() as tx:
            assert [tuple(row) for row in tx.execute("SELECT id,active FROM attempts")]==[(a['id'],1)]
        opened=service.api('open',dict(unit='01.09'))
        args=dict(unit='01.09',aid=opened['attempt']['id'],previous=a['id'])
        assert opened['draft']=={} and len(opened['previousEditions'])==1
        old=service.api('previous_edition',args)
        assert old['source'] is None and old['draft']['editor']['text']=='privateCode'
        assert not (tmp_path/'projects'/'01.09'/f"v6-{a['id']}-{a['seed']}").exists()
        for code in (False,True):
            report=json.dumps(db.report(code))
            assert 'privateCode' not in report and 'privateAnswer' not in report
        with pytest.raises(ValueError):
            service.api('previous_edition',dict(args,previous=args['aid']))
        with pytest.raises(ValueError):
            service.api('previous_edition',dict(args,unit='01.01',aid=db.attempt('01.01')['id']))
        with pytest.raises(ValueError):
            service.api('previous_edition',dict(args,profileId='obsolete'))
        assert service.api('previous_edition',args)==old
    finally:
        service.jobs.close()


def test_feedback_summary_handles_a_repeated_partial_run(tmp_path):
    path=tmp_path/'events.jsonl'
    row={'kind':'start','run':'123456-abc123','t':'2026-01-01T10:00:00.000','n':1,
         'version':'0.0.1','name':'private name','email':'personal@example.com'}
    path.write_text(json.dumps(row)+'\n',encoding='utf8')
    data=summarize([path,path])
    assert data['events']==data['runs']==data['quality']['duplicates']==1
    assert data['groups']==[dict(version='0.0.1',state='no-stop',runs=1)]
    assert not any(v in json.dumps(data) for v in (row['name'],row['email'],row['run']))


def test_case_history_carries_public_captions_only(tmp_path):
    service=Service(tmp_path)
    try:
        before=service.api('course',{})['caseQuestions']['robot24']
        answers={'q1':'0.86','q2':'0','q3':'0.72'}
        result=service.api('case_check',dict(name='robot24',answers=answers))
        assert result['passed']
        record=service.store.report()['caseRuns'][0]
        assert record['answers']==answers
        assert record['params']['questions']==[
            {k:v for k,v in q.items() if k in ('id','type','prompt','options')} for q in before]
    finally:
        service.jobs.close()
