"""SMTP email transport, validation, and HTML/plain message formatting."""
from __future__ import annotations

import html
import re
import smtplib
import ssl
import urllib.parse
from email.message import EmailMessage
from email.utils import formataddr

EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,63}\Z")
HOST_RE = re.compile(r"^[A-Za-z0-9.-]{1,120}\Z")


class EmailDeliveryFailure(Exception):
    """Explicit failure before SMTP server accepted DATA (safe to retry)."""


class AmbiguousEmailDelivery(Exception):
    """Connection dropped or timed out during/after DATA; do not auto-retry."""


def normalize_email(value: object) -> str:
    email = str(value or '').strip().lower()
    if not email or len(email) > 120 or '..' in email or not EMAIL_RE.fullmatch(email):
        raise ValueError('请输入有效的电子邮箱地址')
    return email


def mask_email(email: str) -> str:
    local, _, domain = email.partition('@')
    if len(local) <= 2:
        masked = local[:1] + '***'
    else:
        masked = local[:2] + '***' + local[-1:]
    return f'{masked}@{domain}'


def sanitize_header(text: object, limit: int = 160) -> str:
    cleaned = re.sub(r'[\r\n\t]+', ' ', str(text or '')).strip()
    return cleaned[:limit]


def safe_http_url(url: object) -> str:
    value = str(url or '').strip()
    try:
        parts = urllib.parse.urlsplit(value)
    except ValueError:
        return ''
    if parts.scheme in ('http', 'https') and parts.netloc:
        return value
    return ''


def validate_smtp_config(raw: dict, existing_password: str = '') -> dict:
    if not isinstance(raw, dict):
        raise ValueError('SMTP 配置格式无效')
    host = str(raw.get('host') or '').strip()
    if host and not HOST_RE.fullmatch(host):
        raise ValueError('SMTP 服务器地址格式无效')
    port_raw = raw.get('port', 465)
    if isinstance(port_raw, bool) or not str(port_raw).isdigit():
        raise ValueError('SMTP 端口必须为 1–65535 的整数')
    port = int(port_raw)
    if not 1 <= port <= 65535:
        raise ValueError('SMTP 端口必须为 1–65535 的整数')
    security = str(raw.get('security') or 'ssl').strip().lower()
    if security not in ('ssl', 'starttls', 'none'):
        raise ValueError('SMTP 加密方式仅支持 ssl、starttls 或 none')
    username = sanitize_header(raw.get('username') or '', 120)
    sender_raw = str(raw.get('sender_email') or username or '').strip()
    sender_email = normalize_email(sender_raw) if sender_raw else ''
    sender_name = sanitize_header(raw.get('sender_name') or '东方知讯校园通知助手', 60) or '东方知讯校园通知助手'
    password_input = str(raw.get('password') or '')
    password = password_input if password_input else existing_password
    if len(password) > 256:
        raise ValueError('SMTP 授权码或密码过长')
    public_base_url = str(raw.get('public_base_url') or '').strip().rstrip('/')
    if public_base_url:
        parsed = urllib.parse.urlsplit(public_base_url)
        if parsed.scheme not in ('http', 'https') or not parsed.netloc or parsed.query or parsed.fragment:
            raise ValueError('对外访问地址需以 http:// 或 https:// 开头')
        public_base_url = f'{parsed.scheme}://{parsed.netloc}{parsed.path.rstrip("/")}'
    enabled = bool(raw.get('enabled', True))
    if enabled and host and not sender_email:
        raise ValueError('请填写发件人邮箱地址')
    return {
        'enabled': enabled,
        'host': host,
        'port': port,
        'security': security,
        'username': username,
        'password': password,
        'sender_email': sender_email,
        'sender_name': sender_name,
        'public_base_url': public_base_url,
    }


def smtp_configured(smtp_cfg: dict) -> bool:
    return bool(
        isinstance(smtp_cfg, dict)
        and smtp_cfg.get('host')
        and smtp_cfg.get('sender_email')
    )


def _open_client(smtp_cfg: dict, timeout: int = 20):
    if not smtp_configured(smtp_cfg):
        raise EmailDeliveryFailure('尚未配置 SMTP 发信服务器或发件人邮箱')
    host = smtp_cfg['host']
    port = int(smtp_cfg['port'])
    security = smtp_cfg.get('security', 'ssl')
    context = ssl.create_default_context()
    try:
        if security == 'ssl':
            client = smtplib.SMTP_SSL(host, port, timeout=timeout, context=context)
        else:
            client = smtplib.SMTP(host, port, timeout=timeout)
            client.ehlo()
            if security == 'starttls':
                client.starttls(context=context)
                client.ehlo()
        username = smtp_cfg.get('username') or smtp_cfg.get('sender_email') or ''
        password = smtp_cfg.get('password') or ''
        if username and password:
            client.login(username, password)
        return client
    except smtplib.SMTPAuthenticationError as error:
        raise EmailDeliveryFailure(f'SMTP 账号或授权码认证失败 ({error.smtp_code})') from None
    except smtplib.SMTPException as error:
        raise EmailDeliveryFailure(f'SMTP 连接或握手失败：{str(error)[:120]}') from None
    except (TimeoutError, OSError, ssl.SSLError) as error:
        raise EmailDeliveryFailure(f'无法连接 SMTP 服务器：{str(error)[:120]}') from None


class SMTPMailer:
    """Reusable SMTP connection classifying pre-DATA and in-DATA failures safely."""

    def __init__(self, smtp_cfg: dict, timeout: int = 20):
        self.smtp_cfg = smtp_cfg
        self.timeout = timeout
        self.client = None

    def __enter__(self):
        self.client = _open_client(self.smtp_cfg, timeout=self.timeout)
        return self

    def __exit__(self, *_):
        if self.client is not None:
            try:
                self.client.quit()
            except Exception:
                try:
                    self.client.close()
                except Exception:
                    pass
            self.client = None

    def send(self, message: EmailMessage) -> None:
        if self.client is None:
            self.client = _open_client(self.smtp_cfg, timeout=self.timeout)
        try:
            self.client.noop()
        except Exception:
            try:
                self.client.close()
            except Exception:
                pass
            self.client = _open_client(self.smtp_cfg, timeout=self.timeout)
        try:
            self.client.send_message(message)
        except (smtplib.SMTPRecipientsRefused, smtplib.SMTPSenderRefused) as error:
            raise EmailDeliveryFailure(f'收件人或发件人被服务器拒收：{str(error)[:120]}') from None
        except smtplib.SMTPDataError as error:
            if error.smtp_code and 500 <= error.smtp_code < 600:
                raise EmailDeliveryFailure(f'邮件内容被拒绝 ({error.smtp_code})') from None
            raise AmbiguousEmailDelivery('邮件发送回执异常，结果不确定') from None
        except (smtplib.SMTPServerDisconnected, smtplib.SMTPException, TimeoutError, OSError):
            try:
                self.client.close()
            except Exception:
                pass
            self.client = None
            raise AmbiguousEmailDelivery('SMTP 发送过程中连接中断或超时，结果不确定') from None


def probe_smtp(smtp_cfg: dict) -> dict:
    if not smtp_configured(smtp_cfg):
        return {'connected': False, 'message': '尚未配置 SMTP 发信邮箱'}
    if not smtp_cfg.get('enabled', True):
        return {'connected': False, 'message': 'SMTP 发信已配置，当前处于关闭状态'}
    try:
        with SMTPMailer(smtp_cfg, timeout=12) as mailer:
            mailer.client.noop()
        return {
            'connected': True,
            'message': f"SMTP 已就绪 · {smtp_cfg['host']}:{smtp_cfg['port']} ({smtp_cfg['sender_email']})",
        }
    except EmailDeliveryFailure as error:
        return {'connected': False, 'message': str(error)}


def _wrap_html(title: str, badge: str, body_html: str, footer_html: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:24px 12px;background:#f4f6f7;color:#26323b;font-family:'Microsoft YaHei','Segoe UI',sans-serif;">
  <div style="max-width:640px;margin:0 auto;background:#ffffff;border:1px solid #e1e6ea;border-top:3px solid #486d77;border-radius:8px;overflow:hidden;">
    <div style="padding:24px 28px 18px;border-bottom:1px solid #edf1f4;">
      <div style="font-size:11px;letter-spacing:1px;color:#6c8b95;font-weight:600;margin-bottom:8px;">{html.escape(badge)}</div>
      <h1 style="margin:0;font-size:19px;line-height:1.5;color:#243742;">{html.escape(title)}</h1>
    </div>
    <div style="padding:22px 28px;font-size:14px;line-height:1.85;color:#41535f;">
      {body_html}
    </div>
    <div style="padding:16px 28px;background:#f8fafb;border-top:1px solid #edf1f4;font-size:12px;line-height:1.7;color:#7a8891;">
      {footer_html}
    </div>
  </div>
</body>
</html>"""


def _base_message(smtp_cfg: dict, recipient: str, subject: str, plain_text: str, html_text: str) -> EmailMessage:
    msg = EmailMessage()
    msg['Subject'] = sanitize_header(subject, 180)
    msg['From'] = formataddr((sanitize_header(smtp_cfg.get('sender_name') or '东方知讯校园通知助手', 60), smtp_cfg['sender_email']))
    msg['To'] = normalize_email(recipient)
    msg.set_content(plain_text, charset='utf-8')
    msg.add_alternative(html_text, subtype='html', charset='utf-8')
    return msg


def build_notice_email(smtp_cfg: dict, recipient: str, item: dict, unsubscribe_token: str = '') -> EmailMessage:
    source_name = sanitize_header(item.get('source_name') or '校园部门', 80)
    title = sanitize_header(item.get('title') or '(无标题通知)', 180)
    pub_date = sanitize_header(item.get('pub_date') or '日期未标明', 40)
    deadline = sanitize_header(item.get('deadline') or '', 40)
    category_name = sanitize_header(item.get('category_name') or '公开通知', 40)
    url = safe_http_url(item.get('url'))
    raw_body = str(item.get('digest') or item.get('body') or '')
    excerpt = re.sub(r'<[^>]+>', ' ', raw_body)
    excerpt = re.sub(r'\s+', ' ', excerpt).strip()[:500] or '请点击下方链接查看学校官网通知正文及附件。'

    base_url = str(smtp_cfg.get('public_base_url') or '').rstrip('/')
    manage_url = f'{base_url}/subscribe' if base_url else ''
    unsub_url = f'{base_url}/subscribe?unsubscribe={urllib.parse.quote(unsubscribe_token)}' if (base_url and unsubscribe_token) else ''

    subject = f'【校园通知·{source_name}】{title}'
    plain_lines = [
        f'发布部门：{source_name}',
        f'通知分类：{category_name}',
        f'发布日期：{pub_date}',
    ]
    if deadline:
        plain_lines.append(f'截止日期：{deadline}')
    plain_lines.extend(['', title, '', excerpt, ''])
    if url:
        plain_lines.append(f'查看学校原文：{url}')
    if manage_url:
        plain_lines.append(f'管理订阅部门：{manage_url}')
    if unsub_url:
        plain_lines.append(f'取消邮件订阅：{unsub_url}')

    meta_html = (
        f'<p style="margin:0 0 14px;font-size:13px;color:#5e727e;">'
        f'<strong>发布部门：</strong>{html.escape(source_name)} &nbsp;·&nbsp; '
        f'<strong>分类：</strong>{html.escape(category_name)} &nbsp;·&nbsp; '
        f'<strong>发布日期：</strong>{html.escape(pub_date)}'
        + (f' &nbsp;·&nbsp; <strong style="color:#a4583f;">截止：{html.escape(deadline)}</strong>' if deadline else '')
        + '</p>'
    )
    excerpt_html = f'<p style="margin:0 0 20px;padding:14px 16px;background:#f7f9fa;border-left:3px solid #6b919c;border-radius:4px;">{html.escape(excerpt)}</p>'
    button_html = (
        f'<p style="margin:0;"><a href="{html.escape(url, quote=True)}" target="_blank" rel="noopener noreferrer" '
        f'style="display:inline-block;padding:10px 18px;background:#486d77;color:#ffffff;text-decoration:none;border-radius:5px;font-size:13px;font-weight:600;">查看学校原文 ↗</a></p>'
        if url else ''
    )
    footer_parts = ['本邮件由「东方知讯校园通知助手」根据你的部门订阅自动投递，内容来自学校公开官网。']
    if manage_url or unsub_url:
        links = []
        if manage_url:
            links.append(f'<a href="{html.escape(manage_url, quote=True)}" style="color:#486d77;">修改订阅部门</a>')
        if unsub_url:
            links.append(f'<a href="{html.escape(unsub_url, quote=True)}" style="color:#9a5a44;">一键退订</a>')
        footer_parts.append(' &nbsp;|&nbsp; '.join(links))
    html_text = _wrap_html(title, f'CAMPUS NOTICE · {source_name}', meta_html + excerpt_html + button_html, '<br>'.join(footer_parts))
    return _base_message(smtp_cfg, recipient, subject, '\n'.join(plain_lines), html_text)


def build_code_email(smtp_cfg: dict, recipient: str, code: str) -> EmailMessage:
    subject = '【东方知讯】邮箱订阅验证码'
    plain_text = (
        f'你的邮箱验证码为：{code}\n\n'
        '验证码 10 分钟内有效，用于验证并保存或修改你的校园通知订阅部门。\n'
        '如果这不是你本人操作，请直接忽略此邮件。'
    )
    body_html = (
        '<p style="margin:0 0 14px;">你正在验证校园通知邮件订阅邮箱，本次验证码为：</p>'
        f'<div style="margin:0 0 18px;padding:14px 20px;background:#eef4f6;border-radius:6px;font-size:28px;font-weight:700;letter-spacing:6px;color:#2f5560;text-align:center;font-family:Consolas,monospace;">{html.escape(code)}</div>'
        '<p style="margin:0;font-size:13px;color:#687782;">验证码 <strong>10 分钟</strong>内有效。如非本人操作，请忽略此邮件。</p>'
    )
    html_text = _wrap_html('邮箱订阅验证', '东方知讯 · 学生订阅验证', body_html, '此邮件为系统验证邮件，请勿直接回复。')
    return _base_message(smtp_cfg, recipient, subject, plain_text, html_text)


def build_confirmation_email(smtp_cfg: dict, recipient: str, sources: list[str], unsubscribe_token: str = '', updated: bool = False) -> EmailMessage:
    action = '订阅部门已更新' if updated else '邮箱订阅已生效'
    subject = f'【东方知讯】{action}'
    dept_text = '、'.join(sources)
    base_url = str(smtp_cfg.get('public_base_url') or '').rstrip('/')
    manage_url = f'{base_url}/subscribe' if base_url else ''
    unsub_url = f'{base_url}/subscribe?unsubscribe={urllib.parse.quote(unsubscribe_token)}' if (base_url and unsubscribe_token) else ''
    plain_lines = [
        f'你的邮箱 {recipient} 已完成校园通知订阅设置（共 {len(sources)} 个部门）：',
        dept_text,
        '',
        '系统后续抓到上述部门的新通知时，将第一时间发送到本邮箱（历史旧通知不会重复刷屏发送）。',
    ]
    if manage_url:
        plain_lines.append(f'修改订阅：{manage_url}')
    if unsub_url:
        plain_lines.append(f'退订通知：{unsub_url}')
    chips = ''.join(
        f'<span style="display:inline-block;margin:4px 6px 4px 0;padding:4px 10px;background:#eef4f5;color:#365a65;border-radius:4px;font-size:12px;">{html.escape(name)}</span>'
        for name in sources
    )
    body_html = (
        f'<p style="margin:0 0 12px;">你已成功订阅以下 <strong>{len(sources)}</strong> 个学院/部门的校园通知：</p>'
        f'<div style="margin:0 0 18px;">{chips}</div>'
        '<p style="margin:0;font-size:13px;color:#5e707a;">后续有新的公开通知发布时将自动投递到此邮箱，已有历史通知不会集中补发。</p>'
    )
    links = []
    if manage_url:
        links.append(f'<a href="{html.escape(manage_url, quote=True)}" style="color:#486d77;">修改订阅部门</a>')
    if unsub_url:
        links.append(f'<a href="{html.escape(unsub_url, quote=True)}" style="color:#9a5a44;">取消全部订阅</a>')
    footer = ' &nbsp;|&nbsp; '.join(links) if links else '如需修改或退订，可在学生订阅网页重新验证本邮箱后调整。'
    html_text = _wrap_html(action, '东方知讯 · 订阅确认', body_html, footer)
    return _base_message(smtp_cfg, recipient, subject, '\n'.join(plain_lines), html_text)


def build_test_email(smtp_cfg: dict, recipient: str) -> EmailMessage:
    subject = '【东方知讯】SMTP 发信测试邮件'
    plain_text = '这是一封来自「东方知讯校园通知管理中心」的 SMTP 测试邮件。收到此邮件说明发信服务器与授权配置已正常生效。'
    body_html = '<p style="margin:0;">这是一封来自 <strong>东方知讯校园通知管理中心</strong> 的测试邮件。收到此邮件说明 SMTP 服务器、端口、加密方式与发信账号均已配置成功。</p>'
    html_text = _wrap_html('SMTP 发信配置测试成功', '东方知讯 · 系统测试', body_html, '仅用于管理员验证发信通道。')
    return _base_message(smtp_cfg, recipient, subject, plain_text, html_text)
