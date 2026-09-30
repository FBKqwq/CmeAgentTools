import base64
import copy
import io
import json
from urllib.parse import parse_qs

import pytest
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from scripts import repair_platform_skill_descriptions as maintenance
from scripts.repair_platform_skill_descriptions import recover_description


@pytest.mark.parametrize('rounds', [1, 5, 16])
def test_repeated_escape_recovery_preserves_description_meaning(rounds):
    escaped = '\\' * (2 ** rounds - 1) + '"'
    damaged = f'Find skills for {escaped}how do I do X{escaped}; keep everything else.'
    recovered = recover_description(damaged)
    assert recovered == 'Find skills for “how do I do X”; keep everything else.'
    assert recover_description(recovered) == recovered


def test_plain_descriptions_are_unchanged():
    plain = 'Keep the literal path C:\\skills and "quoted terms".'
    assert recover_description(plain) == plain


@pytest.mark.parametrize('text', ['A \\\\"quote\\\\".', 'A \\"unpaired.', 'Path C:\\skills; \\"quote\\".'])
def test_ambiguous_escaping_requires_manual_review(text):
    with pytest.raises(ValueError):
        recover_description(text)


@pytest.mark.parametrize('status', [True, False, '0'])
def test_platform_login_encrypts_password_and_checks_failure(monkeypatch, status):
    private_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    public_key = private_key.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    requests = []

    class Opener:
        def open(self, request, timeout):
            requests.append(request)
            if len(requests) == 1:
                value = {'data': base64.b64encode(public_key).decode('ascii')}
            else:
                fields = parse_qs(request.data.decode('utf-8'))
                assert fields['account'] == ['admin']
                encrypted = base64.b64decode(fields['password'][0])
                assert private_key.decrypt(encrypted, padding.PKCS1v15()) == b'TEST_PASSWORD'
                assert b'TEST_PASSWORD' not in request.data
                value = {'status': status, 'token': 'TEST_TOKEN', 'refreshToken': 'TEST_REFRESH'}
            return io.BytesIO(json.dumps(value).encode('utf-8'))

    opener = Opener()
    monkeypatch.setattr(maintenance.urllib.request, 'build_opener', lambda *_: opener)
    if status is True:
        actual, headers = maintenance._authenticated_client('https://das.example/', 'admin', 'TEST_PASSWORD')
        assert actual is opener
        assert headers == {'das-access-token': 'TEST_TOKEN', 'das-access-refresh-token': 'TEST_REFRESH'}
    else:
        with pytest.raises(RuntimeError, match='Platform login failed'):
            maintenance._authenticated_client('https://das.example/', 'admin', 'TEST_PASSWORD')
    assert [request.full_url for request in requests] == [
        'https://das.example/health/public-key', 'https://das.example/pm/system/login']


@pytest.mark.parametrize('apply', [False, True])
def test_repair_backups_and_only_changes_description(monkeypatch, tmp_path, apply):
    original = {'name': 'example', 'description': 'Find \\"a skill\\".',
                'instruction': 'Keep this instruction.', 'enabled': True, 'parameters': {'mode': 'exact'}}
    current = copy.deepcopy(original)
    writes = []
    monkeypatch.setenv('CMEAGENT_PLATFORM_PASSWORD', 'TEST_PASSWORD')
    monkeypatch.setattr(maintenance, '_authenticated_client', lambda *_: (object(), {}))

    def request(_opener, method, url, *, payload=None, headers=None):
        if method == 'POST':
            writes.append(copy.deepcopy(payload))
            current.update(payload)
            return {'status': True}
        return copy.deepcopy([current] if url.endswith('/skills/') else current)

    monkeypatch.setattr(maintenance, '_open_json', request)
    output = tmp_path / 'repair'
    proof = maintenance.repair('https://das.example', output, apply=apply)
    assert json.loads((output / 'before.private.json').read_text('utf-8')) == [original]
    assert proof['applied'] is apply
    assert writes == ([{**original, 'description': 'Find “a skill”.'}] if apply else [])
    assert {key: value for key, value in current.items() if key != 'description'} == {
        key: value for key, value in original.items() if key != 'description'}


def test_concurrent_skill_change_is_preserved(monkeypatch, tmp_path):
    original = {'name': 'example', 'description': 'Find \\"a skill\\".', 'instruction': 'Original'}
    methods = []
    monkeypatch.setenv('CMEAGENT_PLATFORM_PASSWORD', 'TEST_PASSWORD')
    monkeypatch.setattr(maintenance, '_authenticated_client', lambda *_: (object(), {}))

    def request(_opener, method, url, **_kwargs):
        methods.append(method)
        if url.endswith('/skills/'):
            return [original]
        return {**original, 'instruction': 'A concurrent edit'}

    monkeypatch.setattr(maintenance, '_open_json', request)
    with pytest.raises(RuntimeError, match='Concurrent skill change'):
        maintenance.repair('https://das.example', tmp_path / 'repair', apply=True)
    assert methods == ['GET', 'GET']
