import json
from pathlib import Path

import pytest

from ops.deploy import existing_host as deploy

OLD = '1' * 40
NEW = '2' * 40
OLD_IMAGE = 'sha256:' + 'a' * 64
NEW_IMAGE = 'sha256:' + 'b' * 64
TARGET = 'ghcr.io/bambale0/ooo:' + NEW
DIGEST = 'sha256:' + 'c' * 64
PINNED = TARGET.rsplit(':', 1)[0] + '@' + DIGEST
SERVICES = ('app', 'worker', 'webhook_worker', 'telegram')


class FakeDocker:
    def __init__(self):
        self.calls = []
        self.image = OLD_IMAGE
        self.revision = OLD
        self.fail = None
        self.failed = False
        self.local = False
        self.pulls = 0

    def __call__(self, args, *, env=None, timeout=60):
        args = list(args)
        self.calls.append((args, dict(env or {})))
        desired = (env or {}).get('APP_REVISION', OLD)
        if args[:2] == ['docker', 'pull']:
            assert args[-1] == PINNED
            self.pulls += 1
            if self.fail == 'pull':
                raise deploy.DeployError('pull failed')
            self.local = True
            if self.fail == 'pull_after_download':
                raise deploy.DeployError('pull failed after download')
            return ''
        if args[:3] == ['docker', 'image', 'inspect']:
            assert args[-1] == PINNED
            if not self.local:
                raise deploy.DeployError('image missing')
            assert all(field in args[4] for field in ('.Id', 'org.opencontainers.image.revision', '.RepoDigests'))
            label = OLD if self.fail == 'label' else NEW
            digests = [PINNED if self.fail != 'digest' else TARGET]
            return "\n".join(map(json.dumps, (NEW_IMAGE, label, digests)))
        if args[:2] == ['docker', 'inspect']:
            return self.image + ' true'
        if 'config' in args:
            return json.dumps({'name': 'ooo', 'services': dict.fromkeys(SERVICES, {})})
        if 'ps' in args:
            return args[-1] + '-id\n'
        if 'run' in args:
            assert '--no-deps' in args
            assert args[-3:] == ['alembic', 'current', '--check-heads']
            if self.fail == 'schema':
                raise deploy.DeployError('migration needed')
            return ''
        if 'up' in args:
            assert '--no-deps' in args and '--no-build' in args
            targets = args[args.index('never') + 1:]
            assert targets in [list(SERVICES[1:]), ['app']]
            self.image = (env or {})['NEIRONYCH_IMAGE']
            self.revision = desired
            if self.fail == ('api_up' if targets == ['app'] else 'up') and desired == NEW and not self.failed:
                self.failed = True
                raise deploy.DeployError('partial start failed')
            return ''
        if 'exec' in args:
            if self.fail == 'health' and desired == NEW and args[-2] == deploy.READINESS_CHECK:
                raise deploy.DeployError('readiness failed')
            assert args[-1] == self.revision
            return ''
        raise AssertionError(args)


def test_workers_verified_before_api_switch(tmp_path, monkeypatch):
    fake = FakeDocker()
    monkeypatch.setattr(deploy, 'command', fake)
    release = deploy.HostRelease(tmp_path, NEW, TARGET, DIGEST, attempts=1)
    release.env.update(NEIRONYCH_IMAGE=NEW_IMAGE, APP_REVISION=NEW)
    release.switch_workers(NEW_IMAGE)
    calls = [args for args, _ in fake.calls]
    assert [a[a.index('never') + 1:] for a in calls if 'up' in a] == [list(SERVICES[1:])]
    assert [a[a.index('-T') + 1] for a in calls if 'exec' in a] == list(SERVICES[1:])
    assert not any('app' in a for a in calls)


@pytest.fixture
def fixture(tmp_path, monkeypatch):
    root = tmp_path / 'runtime'
    root.mkdir()
    original = (
        b'# keep\nTOKEN=private-value-never-log\nNEIRONYCH_IMAGE=neironych:old\nAPP_REVISION='
        + OLD.encode() + b'\n'
    )
    (root / '.env').write_bytes(original)
    (root / '.env').chmod(0o600)
    (root / 'REVISION').write_text(OLD + '\n')
    (root / 'docker-compose.prod.yml').write_text('services: {}\n')
    (root / 'compose.host.yml').write_text('name: ooo\n')
    (root / 'releases' / NEW).mkdir(parents=True)
    (root / 'current').symlink_to('releases/' + OLD)
    fake = FakeDocker()
    monkeypatch.setattr(deploy, 'command', fake)
    monkeypatch.setattr(deploy.time, 'sleep', lambda value: None)
    return root, original, fake


def test_env_update_preserves_secrets_comments_and_crlf():
    content = b'# unchanged\r\nTOKEN="keep=verbatim"\r\n export APP_REVISION = "old"\r\nNEIRONYCH_IMAGE=old\r\n'
    result = deploy.updated_env(content, NEW_IMAGE, NEW)
    assert b'TOKEN="keep=verbatim"\r\n' in result
    assert result.count(b'APP_REVISION=') == 1
    assert (b'APP_REVISION=' + NEW.encode() + b'\r\n') in result
    assert b'# unchanged\r\n' in result


def test_env_duplicate_keys_rejected():
    with pytest.raises(deploy.DeployError):
        deploy.updated_env(b'APP_REVISION=a\nAPP_REVISION=b\n', NEW_IMAGE, NEW)


def test_host_release_preserves_topology_and_persists_revision(fixture, capsys):
    root, original, fake = fixture
    deploy.HostRelease(root, NEW, TARGET, DIGEST, attempts=2).execute()
    assert (root / 'REVISION').read_text().strip() == NEW
    assert (root / 'current').readlink() == Path('releases') / NEW
    assert (root / '.env').read_bytes() == deploy.updated_env(original, NEW_IMAGE, NEW)
    assert (root / '.env').stat().st_mode & 0o777 == 0o600
    assert fake.image == NEW_IMAGE
    compose_calls = [args for args, _ in fake.calls if args[:2] == ['docker', 'compose']]
    assert all(str(root / 'compose.host.yml') in args for args in compose_calls)
    assert all('--project-directory' in args for args in compose_calls)
    assert all('nginx' not in args and 'postgres' not in args for args in compose_calls)
    assert not any('upgrade' in args or 'down' in args for args in compose_calls)
    assert [a[a.index('never') + 1:] for a in compose_calls if 'up' in a] == [list(SERVICES[1:]), ['app']]
    assert list((root / 'release-backups').glob('*/.env'))[0].read_bytes() == original
    assert 'private-value-never-log' not in capsys.readouterr().out


@pytest.mark.parametrize('stage', ['pull', 'label', 'digest', 'schema', 'up', 'api_up', 'health'])
def test_failed_release_never_publishes_new_revision(fixture, stage):
    root, original, fake = fixture
    fake.fail = stage
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST, attempts=2).execute()
    assert (root / 'REVISION').read_text().strip() == OLD
    assert (root / '.env').read_bytes() == original
    assert (root / 'current').readlink() == Path('releases') / OLD
    assert fake.image == OLD_IMAGE
    if stage in {'up', 'api_up', 'health'}:
        rollbacks = [env for args, env in fake.calls if 'up' in args and env['APP_REVISION'] == OLD]
        assert rollbacks and rollbacks[-1]['NEIRONYCH_IMAGE'] == OLD_IMAGE
        targets = [a[a.index('never') + 1:] for a, _ in fake.calls if 'up' in a]
        assert targets == [list(SERVICES[1:])] + ([] if stage == 'up' else [['app'], ['app']]) + [list(SERVICES[1:])]


def test_missing_host_override_fails_without_docker_side_effects(fixture):
    root, _, fake = fixture
    (root / 'compose.host.yml').unlink()
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert not fake.calls


def test_idempotent_release_does_not_restart_services(fixture):
    root, _, fake = fixture
    deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    fake.calls.clear()
    deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert not any('up' in args or 'pull' in args or 'run' in args for args, _ in fake.calls)


def test_missing_runtime_process_blocks_release(fixture):
    root, _, fake = fixture
    original = fake.__call__

    def missing(args, **kwargs):
        if 'ps' in args and args[-1] == 'telegram':
            return ''
        return original(args, **kwargs)

    deploy.command = missing
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert not any('pull' in args or 'up' in args for args, _ in fake.calls)


def test_bad_revision_rejected_before_any_docker_call(fixture):
    root, _, fake = fixture
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, '../escape', TARGET, DIGEST).execute()
    assert not fake.calls


def test_multiple_pollers_are_rejected_before_pull(fixture, monkeypatch):
    root, _, fake = fixture
    original = fake.__call__

    def scaled(args, **kwargs):
        if 'config' in args:
            config = json.loads(original(args, **kwargs))
            config['services']['telegram']['scale'] = 2
            return json.dumps(config)
        return original(args, **kwargs)

    monkeypatch.setattr(deploy, 'command', scaled)
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert not any('up' in args or 'pull' in args for args, _ in fake.calls)


def test_persistence_failure_rolls_back_partial_release(fixture, monkeypatch):
    root, original, fake = fixture
    write = deploy.atomic_write
    failed = False

    def fail_once(path, content):
        nonlocal failed
        if path.name == 'REVISION' and content.strip() == NEW.encode() and not failed:
            failed = True
            raise OSError('disk error')
        return write(path, content)

    monkeypatch.setattr(deploy, 'atomic_write', fail_once)
    with pytest.raises(OSError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert fake.image == OLD_IMAGE
    assert (root / '.env').read_bytes() == original
    assert (root / 'REVISION').read_text().strip() == OLD
    assert (root / 'current').readlink() == Path('releases') / OLD


@pytest.mark.parametrize('local', [True, False])
def test_verified_cached_image_recovers_registry_failure(fixture, local):
    root, _, fake = fixture
    fake.local = local
    fake.fail = 'pull' if local else 'pull_after_download'
    deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert fake.pulls == (0 if local else 1)
    assert (root / 'REVISION').read_text().strip() == NEW


@pytest.mark.parametrize('stage', ['label', 'digest'])
def test_invalid_cached_image_fails_closed(fixture, stage):
    root, original, fake = fixture
    fake.local = True
    fake.fail = stage
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert fake.pulls == 0
    assert (root / '.env').read_bytes() == original
    assert not any('up' in args or 'run' in args for args, _ in fake.calls)


def test_invalid_digest_rejected_before_docker(fixture):
    root, _, fake = fixture
    with pytest.raises(deploy.DeployError):
        deploy.HostRelease(root, NEW, TARGET, 'bad').execute()
    assert not fake.calls


def test_digest_inspection_is_atomic_after_docker_pull(fixture, monkeypatch, capsys):
    root, _, fake = fixture
    inspect_calls = []

    def production_like(args, **kwargs):
        if args[:3] == ["docker", "image", "inspect"]:
            inspect_calls.append(args)
            if not fake.local:
                raise deploy.DeployError("not found")
            template = args[4]
            if all(field in template for field in (".Id", "org.opencontainers.image.revision", ".RepoDigests")):
                return "\n".join(map(json.dumps, (NEW_IMAGE, NEW, [PINNED])))
            if template == "{{.Id}}":
                return NEW_IMAGE
            raise deploy.DeployError("Command failed with exit 255; inspect the host privately")
        return fake(args, **kwargs)

    monkeypatch.setattr(deploy, "command", production_like)
    deploy.HostRelease(root, NEW, TARGET, DIGEST).execute()
    assert len(inspect_calls) == 2 and fake.pulls == 1
    assert (root / "REVISION").read_text().strip() == NEW
    assert "DEPLOY_IMAGE_DIGEST_VERIFIED" in capsys.readouterr().out
