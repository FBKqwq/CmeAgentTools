"""Repair escaped skill descriptions without changing skill behavior.

DAS-PM currently injects global skill descriptions into model tool schemas.
Repeatedly persisted quote escapes can make a short description occupy the
entire request budget. This is an explicit maintenance operation, not a runtime
filter. Typographic quotes avoid reintroducing ASCII quote escaping while the
platform's persistence bug is investigated.
"""
from __future__ import annotations

import argparse
import base64
import copy
import hashlib
import http.cookiejar
import json
import os
import re
import urllib.parse
import urllib.request
from pathlib import Path


def _open_json(opener, method: str, url: str, *, payload=None, headers=None):
    request_headers = dict(headers or {})
    body = None
    if payload is not None:
        body = json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        request_headers['Content-Type'] = 'application/json;charset=utf-8'
    request = urllib.request.Request(url, data=body, headers=request_headers, method=method)
    with opener.open(request, timeout=30) as response:
        return json.load(response)


def _authenticated_client(base_url: str, account: str, password: str):
    """Use DAS-PM's existing RSA login without importing other deployment tools."""
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.asymmetric import padding

    base_url = base_url.rstrip('/')
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
    public_key = _open_json(opener, 'GET', base_url + '/health/public-key')['data']
    key = serialization.load_der_public_key(base64.b64decode(''.join(str(public_key).split())))
    encrypted = base64.b64encode(key.encrypt(password.encode('utf-8'), padding.PKCS1v15())).decode('ascii')
    body = urllib.parse.urlencode({'account': account, 'password': encrypted}).encode('utf-8')
    request = urllib.request.Request(base_url + '/pm/system/login', data=body, method='POST')
    with opener.open(request, timeout=30) as response:
        result = json.load(response)
    if result.get('status') not in (True, '1', 1):
        raise RuntimeError('Platform login failed')
    headers = {}
    for field, header in (('token', 'das-access-token'), ('refreshToken', 'das-access-refresh-token')):
        if result.get(field):
            headers[header] = str(result[field])
    return opener, headers


def recover_description(text: str) -> str:
    """Recover quote-only escaping; refuse ambiguous backslash-bearing text."""
    runs = re.findall(r'\\+(?=")', text)
    if not runs:
        return text
    if re.sub(r'\\+(?=")', '', text).find('\\') != -1:
        raise ValueError('Description contains backslashes unrelated to quotes')
    # Repeated JSON-style escaping produces runs of 1, 3, 7, ... backslashes.
    if any((len(run) + 1) & len(run) for run in runs):
        raise ValueError('Description does not match repeated quote escaping')
    recovered = re.sub(r'\\+(?=")', '', text)
    if recovered.count('"') % 2:
        raise ValueError('Description contains unmatched quotes')
    return re.sub(r'"([^"]*)"', lambda match: '“' + match[1] + '”', recovered)


def digest(value: object) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def repair(base_url: str, output: Path, *, apply: bool) -> dict:
    output.mkdir(parents=True, exist_ok=False)
    opener, headers = _authenticated_client(base_url, 'admin', os.environ['CMEAGENT_PLATFORM_PASSWORD'])
    endpoint = base_url.rstrip('/') + '/pm/ai-agent/skills/'

    def request(method: str, suffix: str = '', payload: dict | None = None):
        result = _open_json(opener, method, endpoint + suffix, payload=payload, headers=headers)
        if isinstance(result, dict) and result.get('status') in (False, '0', 0):
            raise RuntimeError('Platform skill operation failed')
        return result.get('data', result) if isinstance(result, dict) else result

    skills = request('GET')
    changes = []
    for skill in skills:
        description = skill.get('description') or ''
        recovered = recover_description(description)
        if recovered != description:
            after = copy.deepcopy(skill)
            after['description'] = recovered
            changes.append((skill, after))
    (output / 'before.private.json').write_text(json.dumps(skills, ensure_ascii=False, indent=2), 'utf-8')
    (output / 'candidates.private.json').write_text(json.dumps([a for _, a in changes], ensure_ascii=False, indent=2), 'utf-8')
    if apply:
        for before, after in changes:
            current = request('GET', before['name'])
            if digest(current) != digest(before):
                raise RuntimeError('Concurrent skill change: ' + before['name'])
            request('POST', payload=after)
            current = request('GET', before['name'])
            # The platform maintains timestamps and counters itself.
            for key in ('name', 'description', 'instruction', 'enabled', 'scope', 'parameters',
                        'model', 'temperature', 'maxTokens', 'steps', 'systemPrompt', 'userPromptTemplate'):
                if current.get(key) != after.get(key):
                    raise RuntimeError('Skill readback differs: ' + before['name'] + '/' + key)
    proof = {'applied': apply, 'changes': [
        {'name': b['name'], 'before_chars': len(b['description']), 'after_chars': len(a['description']),
         'instruction_unchanged': b['instruction'] == a['instruction'],
         'before_sha256': digest(b), 'candidate_sha256': digest(a)} for b, a in changes]}
    (output / 'result.json').write_text(json.dumps(proof, ensure_ascii=False, indent=2), 'utf-8')
    return proof


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url', default='http://172.18.130.106:8585/das-pm')
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--apply', action='store_true')
    args = parser.parse_args()
    print(json.dumps(repair(args.base_url, args.output, apply=args.apply), ensure_ascii=False))
