from agent import score_report, gold_sieve, verify, Source


def test_score_report_weights():
    src = Source('Official Wire', 'official', 'https://example.com', 1.2)
    assert score_report({'score': 10.0}, src) == 12.0


def test_gold_sieve_filters_empty():
    from agent import Report
    reports = [Report(id='1', title='', source='s', url='u', score=5.0)]
    assert gold_sieve(reports) == []


def test_verify_rejects_speculative():
    from agent import Report
    r = Report(id='1', title='speculative thing', source='s', url='u', score=25.0)
    assert verify(r) is False
