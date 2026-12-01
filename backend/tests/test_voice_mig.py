"""VOICE-MIG: synthetic sockets only; no OpenAI requests or live database."""
import ast
import asyncio
import base64
import io
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from services import ai_models, ai_costs

MINI = 'gpt-realtime-2.1-mini'
ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def isolated(monkeypatch):
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    monkeypatch.setattr(ai_models, '_choices', lambda: {})
    import websockets
    def forbidden(*a, **k):
        raise AssertionError('Unmocked provider connection')
    monkeypatch.setattr(websockets, 'connect', forbidden)


@pytest.mark.parametrize('day', [date(2027, 1, 5), date(2027, 1, 6), date(2027, 2, 25), date(2027, 2, 26)])
@pytest.mark.parametrize('task,old,new', [('speak', 'tts-1', MINI), ('voice_preview', 'gpt-4o-mini-tts', MINI),
                                        ('transcribe', 'whisper-1', 'gpt-transcribe')])
@pytest.mark.parametrize('source', ['default', 'saved', 'env'])
def test_routing_boundaries(monkeypatch, day, task, old, new, source):
    from dataclasses import replace
    monkeypatch.setattr(ai_models, '_today', lambda: day)
    if source == 'saved':
        monkeypatch.setattr(ai_models, '_choices', lambda: {task: [('openai', old)]})
    if source == 'env':
        # These tasks have no legacy env today; cover the resolver if one is added.
        monkeypatch.setitem(ai_models.TASKS, task, replace(ai_models.TASKS[task], legacy_env='VOICE_MIG_TEST_MODEL'))
        monkeypatch.setenv('VOICE_MIG_TEST_MODEL', old)
    expected = old if task == 'transcribe' and source != 'default' and day < date(2027, 2, 26) else new
    assert ai_models.openai_models(task) == [expected]
    assert new in ai_models.TASKS[task].compatible


class Socket:
    def __init__(self, events):
        self.events = iter(events)
        self.sent = []
        self.closed = False
    async def send(self, data):
        self.sent.append(json.loads(data))
    async def recv(self):
        event = next(self.events, None)
        if isinstance(event, BaseException):
            raise event
        if event is None:
            raise RuntimeError('socket closed before response.done')
        return json.dumps(event)
    async def close(self):
        self.closed = True


def events(status='completed'):
    return [{'type': 'session.updated'},
            {'type': 'response.output_audio.delta', 'delta': base64.b64encode(b'\x01\x00' * 20).decode()},
            {'type': 'response.done', 'response': {'status': status, 'usage': {
                'input_tokens': 100, 'output_tokens': 60,
                'input_token_details': {'text_tokens': 100, 'audio_tokens': 0},
                'output_token_details': {'text_tokens': 10, 'audio_tokens': 50}}}}]


@pytest.fixture
def transport(monkeypatch):
    from services import speech, profit_guard
    sockets, recorded = [], []
    async def connect(*a, **kw):
        sock = Socket(events())
        sockets.append(sock)
        return sock
    monkeypatch.setattr(speech.websockets, 'connect', connect)
    real_record = profit_guard.record_realtime_speech
    monkeypatch.setattr(profit_guard, 'record_realtime_speech', lambda **kw: recorded.append(kw))
    return SimpleNamespace(speech=speech, sockets=sockets, recorded=recorded, real_record=real_record)


@pytest.mark.parametrize('voice,expected', [('alloy','alloy'), ('echo','echo'), ('fable','ballad'),
    ('onyx','cedar'), ('nova','shimmer'), ('shimmer','shimmer'), ('marin','marin'), ('unknown','shimmer')])
def test_tts_maps_voices_reads_questions_and_returns_wav(transport, voice, expected):
    import wave
    from services import ai_router
    audio = asyncio.run(ai_router.speech('speak', "What's 2+2?", voice=voice))
    with wave.open(io.BytesIO(audio)) as wav:
        assert (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) == (1, 2, 24000)
        assert wav.readframes(20) == b'\x01\x00' * 20
    sock = transport.sockets[0]
    assert [e['type'] for e in sock.sent] == ['session.update', 'conversation.item.create', 'response.create']
    session = sock.sent[0]['session']
    assert session['model'] == MINI and session['output_modalities'] == ['audio']
    assert session['audio']['output'] == {'format': {'type': 'audio/pcm', 'rate': 24000}, 'voice': expected}
    assert 'exactly' in session['instructions'] and 'not answer' in session['instructions']
    assert sock.sent[1]['item']['content'] == [{'type': 'input_text', 'text': "What's 2+2?"}]
    assert sock.closed
    assert len(transport.recorded) == 1 and transport.recorded[0]['estimated'] is False
    assert transport.recorded[0]['pence'] == pytest.approx((100 * 0.6 + 10 * 2.4 + 50 * 20) * 100 / 1.27 / 1e6)


@pytest.mark.parametrize('failure', ['error', 'failed', 'empty', 'timeout', 'cancelled'])
def test_failures_close_socket_and_record_attempt(transport, monkeypatch, failure):
    from services import ai_router
    ev = {'error': [{'type': 'error', 'error': {'message': 'failed'}}], 'failed': events('failed'),
          'empty': [events()[-1]], 'timeout': [TimeoutError()], 'cancelled': [asyncio.CancelledError()]}[failure]
    sock = Socket(ev if failure == 'failed' else [{'type': 'session.updated'}] + ev)
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=sock))
    with pytest.raises((RuntimeError, TimeoutError, asyncio.CancelledError)):
        asyncio.run(ai_router.speech('speak', 'hello', voice='nova'))
    assert sock.closed and len(transport.recorded) == 1
    assert transport.recorded[0]['pence'] > 0


def test_preview_retries_without_mapping_or_losing_accent(transport, monkeypatch):
    from services import ai_router
    sockets = [Socket([{'type': 'error'}]), Socket(events())]
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(side_effect=sockets))
    asyncio.run(ai_router.speech('voice_preview', 'Hello', voice='nova', instructions='British accent'))
    assert len(transport.recorded) == 1
    for sock in sockets:
        session = sock.sent[0]['session']
        assert session['audio']['output']['voice'] == 'nova'
        assert 'British accent' in session['instructions']
        assert sock.closed


def test_unpriced_model_refused_before_connection(transport, monkeypatch):
    from services import ai_router
    monkeypatch.setattr(ai_costs, 'require_priced', lambda *a: (_ for _ in ()).throw(ai_costs.Unpriced('no price')))
    with pytest.raises(ai_costs.Unpriced):
        asyncio.run(ai_router.speech('speak', 'Hello', voice='nova'))
    assert not transport.sockets and not transport.recorded


def test_aria_session_snapshot():
    import realtime_voice
    actual = realtime_voice.build_session_config('Test instructions', 'shimmer', False, [])
    assert json.dumps(actual) == json.dumps(json.loads((ROOT/'tests/snapshots/voice_mig/aria.json').read_text()))


def test_receptionist_session_snapshot():
    import receptionist_call_handler as handler
    tree = ast.parse((ROOT/'receptionist_call_handler.py').read_text())
    expr = next(n.value for n in ast.walk(tree) if isinstance(n, ast.Assign)
                and any(isinstance(t, ast.Name) and t.id == 'session_config' for t in n.targets))
    model, transcription = handler._voice_models()
    actual = eval(compile(ast.Expression(expr), '<session payload>', 'eval'), {
        'realtime_model': model, 'transcribe_model': transcription, 'system_prompt': 'Test instructions',
        'voice': 'nova', 'OPENAI_AUDIO_FORMAT': handler.OPENAI_AUDIO_FORMAT})
    assert json.dumps(actual) == json.dumps(json.loads((ROOT/'tests/snapshots/voice_mig/receptionist.json').read_text()))


def test_transcription_price_is_explicit_and_within_existing_call_allowance():
    from services import profit_guard
    assert profit_guard.TRANSCRIBE_PENCE_PER_MINUTE['gpt-transcribe'] == pytest.approx(.0045 * 100 / 1.27)
    assert profit_guard.TRANSCRIBE_PENCE_PER_MINUTE['gpt-transcribe'] < profit_guard.VOICE_DEFAULT_PENCE


@pytest.fixture
def preview_client(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from rate_limiting import limiter
    from services import profit_guard
    import receptionist_api as api
    monkeypatch.setattr(limiter, 'enabled', False)
    monkeypatch.setattr(profit_guard, 'permits', lambda purpose: True)
    monkeypatch.setattr(api, 'assert_feature_access', lambda *a: None)
    api._voice_preview_cache.clear()
    monkeypatch.setattr(api, '_preview_cache_get', lambda key: None)
    monkeypatch.setattr(api, '_preview_cache_put', lambda *a: None)
    app = FastAPI()
    app.include_router(api.router)
    app.dependency_overrides[api.get_current_user_business] = lambda: SimpleNamespace(id='biz-test')
    with TestClient(app) as client:
        yield client, api
    api._voice_preview_cache.clear()


def test_every_preset_preserves_live_voice_accent_and_wav_mime(transport, preview_client):
    from services.voice_presets import VOICE_PRESETS, resolve_preset
    from services.voice_instructions import get_accent_instructions
    client, api = preview_client
    for preset in VOICE_PRESETS:
        response = client.post(f'{api.router.prefix}/voice-preview', json={
            'voice_preset_id': preset['id'], 'sample_text': 'Hello there'})
        assert response.status_code == 200, response.text
        assert response.headers['content-type'] == 'audio/wav'
        assert response.content[:4] == b'RIFF'
        expected = resolve_preset(preset['id'])
        session = transport.sockets[-1].sent[0]['session']
        assert session['audio']['output']['voice'] == expected['base_voice']
        assert get_accent_instructions(expected['accent']) in session['instructions']
        assert transport.recorded[-1]['business_id'] == 'biz-test'
    assert len(transport.recorded) == len(VOICE_PRESETS)


def test_legacy_preview_endpoint_and_cache_return_wav(transport, preview_client):
    client, api = preview_client
    voice = api.AVAILABLE_VOICES[0]['id']
    for _ in range(2):
        response = client.get(f'{api.router.prefix}/voices/{voice}/preview')
        assert response.status_code == 200
        assert response.headers['content-type'] == 'audio/wav'
        assert response.content[:4] == b'RIFF'
    assert len(transport.recorded) == 1


def test_preview_failure_is_not_cached_and_unavailable_voice_not_mapped(transport, preview_client, monkeypatch):
    client, api = preview_client
    sock = Socket([{'type': 'error'}])
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(side_effect=[sock, Socket([{'type': 'error'}])]))
    response = client.post(f'{api.router.prefix}/voice-preview', json={'voice_preset_id': 'nova_american'})
    assert response.status_code == 500
    assert sock.sent[0]['session']['audio']['output']['voice'] == 'nova'
    assert not transport.recorded


@pytest.fixture
def tts_client(monkeypatch):
    import main
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from rate_limiting import limiter
    monkeypatch.setattr(limiter, 'enabled', False)
    monkeypatch.setattr(main, 'verify_supabase_token', AsyncMock(return_value=SimpleNamespace(id='test-user')))
    access = []
    real_ai_access = main._assert_ai_access
    monkeypatch.setattr(main, '_assert_ai_access', lambda *a: access.append(a))
    app = FastAPI()
    app.add_api_route('/v1/tts', main.text_to_speech, methods=['POST'])
    app.dependency_overrides[main.get_access_token] = lambda: 'test-token'
    app.dependency_overrides[main.get_session] = lambda: None
    with TestClient(app) as client:
        client.real_ai_access = real_ai_access
        yield client, access


def test_tts_endpoint_contract_cap_access_and_cost(transport, tts_client):
    client, access = tts_client
    response = client.post('/v1/tts', json={'text': 'a' * 5000, 'voice': 'fable'})
    assert response.status_code == 200, response.text
    assert set(response.json()) == {'audio', 'format'}
    assert response.json()['format'] == 'wav'
    assert base64.b64decode(response.json()['audio'])[:4] == b'RIFF'
    assert access == [(None, 'test-user', None, 'aria_voice')]
    assert len(transport.sockets[0].sent[1]['item']['content'][0]['text']) == 4096
    assert len(transport.recorded) == 1
    empty = client.post('/v1/tts', json={'text': ''})
    assert empty.status_code == 400 and len(transport.recorded) == 1


def test_tts_auth_and_feature_gate_prevent_provider_spend(transport, tts_client, monkeypatch):
    import main
    from fastapi import HTTPException
    client, _ = tts_client
    def denied(*a):
        raise HTTPException(status_code=403, detail='Feature unavailable')
    monkeypatch.setattr(main, '_assert_ai_access', denied)
    assert client.post('/v1/tts', json={'text': 'Hello'}).status_code == 403
    monkeypatch.setattr(main, 'verify_supabase_token', AsyncMock(side_effect=HTTPException(status_code=401)))
    assert client.post('/v1/tts', json={'text': 'Hello'}).status_code == 401
    assert not transport.sockets and not transport.recorded


def test_actual_ledger_records_speech_success_and_failed_attempt(tmp_path, monkeypatch):
    from sqlalchemy import create_engine, text
    from services import speech, ai_router, profit_guard
    engine = create_engine('sqlite:///' + str(tmp_path / 'ledger.sqlite'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE usage_meters (business_id TEXT, meter TEXT, period TEXT, value REAL, '
                          'updated_at TEXT, PRIMARY KEY (business_id, meter, period))'))
    monkeypatch.setattr(profit_guard, '_engine', lambda: engine)
    monkeypatch.setattr(profit_guard, 'check_after_record', lambda *a: None)
    monkeypatch.setattr(speech.websockets, 'connect', AsyncMock(side_effect=[
        Socket([{'type': 'session.updated'}, TimeoutError()]), Socket(events())]))
    asyncio.run(ai_router.speech('voice_preview', 'Hello', voice='nova', business_id='test-business'))
    with engine.connect() as conn:
        rows = dict(conn.execute(text('SELECT meter, value FROM usage_meters WHERE business_id = :b'),
                                 {'b': 'test-business'}).all())
    suffix = f'voice:-:openai/{MINI}'
    assert rows[f'ai_calls:{suffix}'] == 2
    assert rows[f'ai_estimated:{suffix}'] == 1
    assert rows[f'ai_pence:{suffix}'] == rows['ai_pence'] > 0


def test_missing_usage_is_conservatively_costed(transport, monkeypatch):
    from services import ai_router
    ev = events()
    del ev[-1]['response']['usage']
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=Socket(ev)))
    asyncio.run(ai_router.speech('speak', 'hello', voice='nova'))
    assert transport.recorded[0]['estimated'] is True
    assert transport.recorded[0]['output_tokens'] == transport.speech.MAX_OUTPUT_TOKENS


def test_priced_realtime_model_is_not_offered_as_a_text_model():
    assert ai_models.why_unusable('briefing', 'openai', MINI) is not None


def test_long_text_can_use_the_models_full_output_capacity(transport):
    from services import ai_router
    asyncio.run(ai_router.speech('speak', 'Hello. ' * 585, voice='nova'))
    # GA's integer limit tops out at 4096, too short for 4096 characters of
    # speech. "inf" means this model's finite maximum (32,000 tokens).
    assert transport.sockets[0].sent[0]['session']['max_output_tokens'] == 'inf'
    assert transport.speech.MAX_OUTPUT_TOKENS == 32_000


def test_real_deadline_closes_a_silent_socket(transport, monkeypatch):
    from services import ai_router
    sock = Socket([])
    async def silent():
        await asyncio.Event().wait()
    sock.recv = silent
    monkeypatch.setattr(transport.speech, 'TIMEOUT_SECONDS', .01)
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=sock))
    with pytest.raises(TimeoutError):
        asyncio.run(ai_router.speech('speak', 'Hello', voice='nova'))
    assert sock.closed and not transport.recorded


def test_audio_deltas_are_joined_in_order(transport, monkeypatch):
    from services import ai_router
    ev = events()
    ev.insert(2, {'type': 'response.output_audio.delta', 'delta': base64.b64encode(b'\x02\x00' * 10).decode()})
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=Socket(ev)))
    audio = asyncio.run(ai_router.speech('speak', 'Hello', voice='nova'))
    import wave
    with wave.open(io.BytesIO(audio)) as wav:
        assert wav.readframes(30) == b'\x01\x00' * 20 + b'\x02\x00' * 10


@pytest.mark.parametrize('task', ['speak', 'voice_preview'])
@pytest.mark.parametrize('old', ['tts-1', 'tts-1-hd', 'gpt-4o-mini-tts'])
def test_every_retired_speech_choice_is_refused_by_admin_and_routing(monkeypatch, task, old):
    monkeypatch.setattr(ai_models, '_today', lambda: date(2027, 1, 6))
    monkeypatch.setattr(ai_models, '_choices', lambda: {task: [('openai', old)]})
    assert ai_models.why_unusable(task, 'openai', old) is not None
    assert ai_models.openai_models(task) == [MINI]


@pytest.mark.parametrize('length,deadline', [(5, 30.3), (4096, 275.76), (5000, 300)])
def test_separate_connection_setup_and_text_scaled_stream_deadlines(transport, monkeypatch, length, deadline):
    from services import ai_router
    deadlines = []
    real_timeout = asyncio.timeout
    def capture_timeout(seconds):
        deadlines.append(seconds)
        return real_timeout(seconds)
    monkeypatch.setattr(asyncio, 'timeout', capture_timeout)
    asyncio.run(ai_router.speech('speak', 'a' * length, voice='nova'))
    assert deadlines == pytest.approx([30, 30, deadline])


@pytest.mark.parametrize('failure', [RuntimeError('rejected'), TimeoutError(), asyncio.CancelledError()])
def test_session_setup_failure_is_not_billable(transport, monkeypatch, failure):
    from services import ai_router
    sock = Socket([failure])
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=sock))
    with pytest.raises(type(failure)):
        asyncio.run(ai_router.speech('speak', 'Hello', voice='nova'))
    assert sock.closed
    assert [event['type'] for event in sock.sent] == ['session.update']
    assert not transport.recorded


@pytest.mark.parametrize('admin', [False, True])
def test_tts_ledger_uses_access_resolved_business(transport, tts_client, tmp_path, monkeypatch, admin):
    import main
    from sqlalchemy import create_engine, text
    from services import profit_guard
    # Exercise the real access helper as well as the endpoint and ledger writer.
    client, _ = tts_client
    monkeypatch.setattr(main, '_assert_ai_access', client.real_ai_access)
    monkeypatch.setattr(profit_guard, 'record_realtime_speech', transport.real_record)
    monkeypatch.setenv('OPENAI_API_KEY', 'test-key')
    monkeypatch.setattr(ai_models, '_choices', lambda: {})
    from rate_limiting import limiter
    monkeypatch.setattr(limiter, 'enabled', False)
    monkeypatch.setattr(main, 'verify_supabase_token', AsyncMock(return_value=SimpleNamespace(id='test-user')))
    monkeypatch.setattr(main, 'is_platform_admin_user', lambda *a: admin)
    business = SimpleNamespace(id='resolved-business')
    monkeypatch.setattr(main, 'get_business_for_user', lambda *a, **kw: business)
    monkeypatch.setattr(main, 'assert_feature_access', lambda *a: None)
    session = SimpleNamespace(exec=lambda *a: SimpleNamespace(first=lambda: business))
    client.app.dependency_overrides[main.get_session] = lambda: session
    monkeypatch.setattr(transport.speech.websockets, 'connect', AsyncMock(return_value=Socket(events())))
    engine = create_engine('sqlite:///' + str(tmp_path / 'ledger.sqlite'))
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE usage_meters (business_id TEXT, meter TEXT, period TEXT, value REAL, '
                          'updated_at TEXT, PRIMARY KEY (business_id, meter, period))'))
    monkeypatch.setattr(profit_guard, '_engine', lambda: engine)
    monkeypatch.setattr(profit_guard, 'check_after_record', lambda *a: None)
    with engine.begin() as conn:
        conn.execute(text('CREATE TABLE platform_meters (meter TEXT, period TEXT, value REAL, '
                          'updated_at TEXT, PRIMARY KEY (meter, period))'))
    assert main._assert_ai_access(session, 'test-user', None, 'aria_voice') is (None if admin else business)
    response = client.post('/v1/tts', json={'text': 'Hello'})
    assert response.status_code == 200, response.text
    with engine.connect() as conn:
        table = 'platform_meters' if admin else 'usage_meters'
        rows = conn.execute(text(f"SELECT value FROM {table} WHERE meter = 'ai_pence'")).all()
        businesses = conn.execute(text('SELECT DISTINCT business_id FROM usage_meters')).scalars().all()
    assert len(rows) == 1
    assert businesses == ([] if admin else [business.id])
    assert rows[0][0] > 0
