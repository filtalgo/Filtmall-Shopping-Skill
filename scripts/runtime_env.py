#!/usr/bin/env python3
"""集中解析 Skill 连接环境：生产为默认，非生产目标只能由可信宿主注入。

环境名、Control 目标、买家 H5 域和地区快照在这里一次解析，避免调用方各自读默认值。
缺失环境变量使用 defaults.json 的生产默认值；显式提供但非法时直接报错，不静默回退。
"""
import json
import os
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urlsplit


SKILL_DIR = Path(__file__).resolve().parents[1]
DEFAULTS_FILE = SKILL_DIR / 'defaults.json'
DATA_DIR = SKILL_DIR / 'data'

ENVIRONMENT_VARIABLE = 'FILTALGO_ENVIRONMENT'
CONTROL_URL_VARIABLE = 'FILTALGO_CONTROL_URL'
AGENT_ID_VARIABLE = 'FILTALGO_AGENT_ID'
BUYER_ORIGIN_VARIABLE = 'FILTALGO_BUYER_MOBILE_ORIGIN'
SUPPORTED_ENVIRONMENTS = ('prod', 'pre')
BUYER_MOBILE_ORIGINS = (
    'https://m.filtalgo.com',
    'https://pre-m.filtalgo.com',
    'https://dev-m.filtalgo.com',
)


class ConfigurationError(ValueError):
    """配置缺失或非法；调用方按 code 转成协议错误。"""

    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class Target:
    environment: str
    control_url: str
    agent_id: str
    buyer_mobile_origin: str
    regions_file: Path


def _read_defaults():
    try:
        data = json.loads(DEFAULTS_FILE.read_text(encoding='utf8'))
    except (OSError, ValueError) as exc:
        raise ConfigurationError('CONFIG_INVALID', '无法读取 defaults.json：%s' % exc) from None
    if not isinstance(data, dict) or not isinstance(data.get('profiles'), dict):
        raise ConfigurationError('CONFIG_INVALID', 'defaults.json 缺少 profiles。')
    return data


def explicit_environment():
    """返回宿主显式设置的环境名；未设置返回 None，用于区分缺失与显式非法。"""
    raw = os.environ.get(ENVIRONMENT_VARIABLE)
    return None if raw is None else raw.strip().lower()


def _environment(data):
    name = explicit_environment()
    if name is None:
        name = str(data.get('environment') or '').strip().lower()
    if name not in SUPPORTED_ENVIRONMENTS:
        raise ConfigurationError(
            'ENVIRONMENT_INVALID',
            '%s 只能为 %s，当前为 %r。' % (ENVIRONMENT_VARIABLE, '/'.join(SUPPORTED_ENVIRONMENTS), name),
        )
    profile = data['profiles'].get(name)
    if not isinstance(profile, dict):
        raise ConfigurationError('CONFIG_INVALID', 'defaults.json 缺少 %s 环境配置。' % name)
    if profile.get('buyer_mobile_origin') not in BUYER_MOBILE_ORIGINS:
        raise ConfigurationError('CONFIG_INVALID', 'defaults.json 的 %s 买家域不可信。' % name)
    regions = profile.get('regions')
    if not isinstance(regions, str) or Path(regions).name != regions:
        raise ConfigurationError('CONFIG_INVALID', 'defaults.json 的 %s 地区快照文件名无效。' % name)
    return name, profile


def environment_name():
    return _environment(_read_defaults())[0]


def buyer_mobile_origin():
    """买家 H5 域名随环境推导；显式变量仅兼容已部署宿主，且必须落在可信白名单。"""
    _name, profile = _environment(_read_defaults())
    value = os.environ.get(BUYER_ORIGIN_VARIABLE)
    if value is None:
        return profile['buyer_mobile_origin']
    if value not in BUYER_MOBILE_ORIGINS:
        raise ConfigurationError(
            'BUYER_ORIGIN_INVALID',
            '%s 只能是 %s。' % (BUYER_ORIGIN_VARIABLE, '、'.join(BUYER_MOBILE_ORIGINS)),
        )
    return value


def regions_file():
    name, profile = _environment(_read_defaults())
    path = DATA_DIR / profile['regions']
    if not path.is_file():
        raise ConfigurationError('CONFIG_INVALID', '缺少 %s 地区快照 %s。' % (name, path.name))
    return path


def _control_url(value):
    text = value.strip() if isinstance(value, str) else ''
    try:
        parts = urlsplit(text)
        parts.port  # 非法端口会在这里抛 ValueError
        valid = (parts.scheme == 'https' and bool(parts.hostname)
                 and not parts.username and not parts.password
                 and not parts.query and not parts.fragment
                 and parts.path in ('', '/') and '#' not in text and '?' not in text
                 and not any(ch.isspace() for ch in text))
    except ValueError:
        valid = False
    if not valid:
        raise ConfigurationError(
            'TARGET_INVALID',
            '%s 必须是不含路径、查询和凭据的 https 地址。' % CONTROL_URL_VARIABLE,
        )
    return text.rstrip('/')


def _agent_id(value):
    value = value.strip() if isinstance(value, str) else ''
    if not value or len(value) > 128 or any(ch.isspace() for ch in value):
        raise ConfigurationError('TARGET_INVALID', '%s 必须是 1-128 位且不含空白。' % AGENT_ID_VARIABLE)
    return value


def resolve(control_url=None, agent_id=None):
    """返回最终 Target；命令行目标参数只做一致性校验，切换环境只认环境变量。"""
    data = _read_defaults()
    name, profile = _environment(data)
    active_buyer_origin = buyer_mobile_origin()
    if active_buyer_origin != profile['buyer_mobile_origin']:
        raise ConfigurationError(
            'ENVIRONMENT_CONFLICT',
            '%s 与当前环境 %s 的买家域不一致，不能跨环境混用。' % (BUYER_ORIGIN_VARIABLE, name),
        )
    if (control_url is None) != (agent_id is None):
        raise ConfigurationError('TARGET_REQUIRED', '--control-url 和 --agent-id 必须成对出现。')

    explicit_origin = os.environ.get(CONTROL_URL_VARIABLE)
    explicit_agent = os.environ.get(AGENT_ID_VARIABLE)
    if name == 'prod':
        if explicit_origin is not None or explicit_agent is not None:
            raise ConfigurationError(
                'ENVIRONMENT_CONFLICT',
                '生产环境不允许设置 %s/%s；测试请设置 %s=pre 后成对注入。'
                % (CONTROL_URL_VARIABLE, AGENT_ID_VARIABLE, ENVIRONMENT_VARIABLE),
            )
        prod_origin, prod_agent = profile.get('control_url'), profile.get('agent_id')
        if not isinstance(prod_origin, str) or not isinstance(prod_agent, str):
            raise ConfigurationError('CONFIG_INVALID', 'defaults.json 缺少生产目标。')
        origin = _control_url(prod_origin)
        agent = _agent_id(prod_agent)
    else:
        if explicit_origin is None or explicit_agent is None:
            raise ConfigurationError(
                'TARGET_REQUIRED',
                '%s=%s 时必须同时设置 %s 与 %s。'
                % (ENVIRONMENT_VARIABLE, name, CONTROL_URL_VARIABLE, AGENT_ID_VARIABLE),
            )
        origin = _control_url(explicit_origin)
        agent = _agent_id(explicit_agent)
        prod_profile = data['profiles'].get('prod') if isinstance(data['profiles'].get('prod'), dict) else {}
        # 非生产环境误填生产目标时直接拒绝，避免 pre 授权落到生产 Agent。
        if origin == prod_profile.get('control_url') and agent == prod_profile.get('agent_id'):
            raise ConfigurationError('ENVIRONMENT_CONFLICT', '%s=%s 不能指向生产目标。' % (ENVIRONMENT_VARIABLE, name))

    if control_url is not None and (_control_url(control_url), _agent_id(agent_id)) != (origin, agent):
        raise ConfigurationError(
            'ENVIRONMENT_CONFLICT',
            '--control-url/--agent-id 与当前环境 %s 的目标不一致；切换环境请设置 %s 及目标变量。'
            % (name, ENVIRONMENT_VARIABLE),
        )
    path = DATA_DIR / profile['regions']
    if not path.is_file():
        raise ConfigurationError('CONFIG_INVALID', '缺少 %s 地区快照 %s。' % (name, path.name))
    return Target(name, origin, agent, profile['buyer_mobile_origin'], path)
