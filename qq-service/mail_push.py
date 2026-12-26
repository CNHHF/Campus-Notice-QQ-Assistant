"""Authenticated, manual, individual campus mail delivery."""
import hashlib
import json, os, re, secrets, smtplib, ssl, subprocess, tempfile, threading, time
from pathlib import Path
from email.message import EmailMessage

DOMAIN = '@zufedfc.edu.cn'
lock = threading.RLock()
sending = threading.Lock()
pending = {}

def students(values, limit):
    if not isinstance(values, list) or len(values)>limit or any(
            not isinstance(x,str) or not re.fullmatch('[0-9]{5,20}',x) for x in values):
        raise ValueError(f'学号须为 5–20 位数字，最多 {limit} 个')
    return list(dict.fromkeys(values))

def agent_cli():
    root = Path(os.environ['APPDATA'])/'npm/node_modules/@tencent-qqmail/agently-cli'
    cli = root/'node_modules/@tencent-qqmail/agently-cli-win32-x64/bin/agently-cli.exe'
    if not cli.is_file():
        raise ValueError('未找到 Agently CLI，请先安装并登录')
    return cli


def agent_run(args, directory=None, timeout=15):
    # Match Windows desktop login even when launched by the development environment.
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith('CODEX_')}
    return subprocess.run([str(agent_cli()), *args], cwd=directory, env=env,
                          capture_output=True, timeout=timeout, creationflags=0x08000000)


def agent_status():
    try:
        result = agent_run(['+me'])
        if result.returncode == 3:
            return dict(ready=False, message='桌面端未授权或授权已过期，请在普通 PowerShell 运行 agently-cli.cmd auth login 后刷新')
        if result.returncode:
            return dict(ready=False, message='无法在线验证，请检查网络后刷新')
        info = json.loads(result.stdout).get('data') or {}
        if 'mail:send' not in info.get('scopes', []):
            return dict(ready=False, message='当前账号没有发信权限，请重新授权')
        aliases = info.get('aliases') or []
        primary = next((x.get('email') for x in aliases if x.get('is_primary')), '')
        return dict(ready=True, message='已在线验证发信权限'+(' · '+primary if primary else ''))
    except FileNotFoundError:
        return dict(ready=False, message='未找到 Agently CLI')
    except (ValueError, TypeError, AttributeError, OSError, subprocess.TimeoutExpired):
        return dict(ready=False, message='无法验证授权，请检查 Agently CLI 和网络后刷新')


def deliver(channel, sender, password, to, body, *, test=False):
    if not re.fullmatch(r'[0-9]{5,20}@zufedfc\.edu\.cn',to):
        raise ValueError('收件人必须使用学号邮箱')
    subject='东方知讯 · 校园通知'
    if channel == 'agent':
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory)/'body.txt').write_text(body, encoding='utf-8')
            extra=[]
            if test:
                subject='【测试】东方知讯 · 校邮箱推送与附件验证'
                (Path(directory)/'CampusNotice-Test.txt').write_text(body, encoding='utf-8-sig')
                extra=['--attachment','./CampusNotice-Test.txt']
            proc = agent_run(['message','+send','--to',to,'--subject',subject,
                                   '--body-file','./body.txt','--body-format','plain',*extra,'--confirmed'],
                                  directory=directory,timeout=40)
            if proc.returncode==3:
                raise ValueError('请检查 Agently 授权后重新登录')
            if proc.returncode:
                raise ValueError('请检查 Agently 登录状态与发信额度')
            result=json.loads(proc.stdout)
            if result.get('queued') is not True and (result.get('data') or {}).get('queued') is not True:
                raise RuntimeError()
        return
    msg=EmailMessage()
    msg['From'],msg['To'],msg['Subject']=sender,to,'东方知讯 · 校园通知'
    msg.set_content(body)
    with smtplib.SMTP_SSL('smtp.exmail.qq.com',465,timeout=25,context=ssl.create_default_context()) as smtp:
        smtp.login(sender,password)
        smtp.send_message(msg)

def claim(service, sid, body):
    # Commit before network I/O. A crash leaves an uncertain claim, never an automatic retry.
    key=hashlib.sha256((sid+'\\0'+body).encode()).hexdigest()
    with service.connect() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("CREATE TABLE IF NOT EXISTS mail_attempt(key TEXT PRIMARY KEY, status TEXT, stamp REAL)")
        now=time.time()
        db.execute("DELETE FROM mail_attempt WHERE stamp<?",(now-86400,))
        row=db.execute("SELECT status FROM mail_attempt WHERE key=?",(key,)).fetchone()
        if row:
            return None
        db.execute("INSERT INTO mail_attempt VALUES(?, 'sending', ?)",(key,now))
    return key

def finish(service,key,status):
    with service.connect() as db:
        if status in ('请检查 Agently 授权后重新登录','企业邮箱认证失败','收件地址被拒绝','未找到 Agently CLI，请先安装并登录'):
            db.execute("DELETE FROM mail_attempt WHERE key=?",(key,))
        else:
            db.execute("UPDATE mail_attempt SET status=?,stamp=? WHERE key=?",(status,time.time(),key))

def handle(service, data):
    path=service.data/'mail-list.json'
    action=data.get('action')
    if action=='agent_status':
        return agent_status()
    with lock:
        allowed=json.loads(path.read_text(encoding='utf-8')) if path.exists() else []
        if action=='list':
            return dict(ids=allowed)
        import mail_auto
        if action in ('settings','configure'):
            if data.get('enabled') and data.get('expected')!=allowed:
                raise ValueError('白名单已改变，请刷新状态后确认')
            return mail_auto.settings(service,data,allowed)
        if action in ('save','add','remove'):
            if sending.locked():
                raise ValueError('正在分发，请稍后修改')
            if action=='save':
                if 'expected' in data and data['expected']!=allowed:
                    raise ValueError('白名单已更新，请重新打开推送清单')
                ids=students(data.get('ids'),1000)
            else:
                sid=students([data.get('sid')],1)[0]
                if action=='add' and sid in allowed:
                    raise ValueError('该学号已在白名单中')
                ids=students(allowed+[sid],1000) if action=='add' else [x for x in allowed if x!=sid]
            if mail_auto.config(service)['enabled']:
                mail_auto.seed(service,[x for x in ids if x not in allowed])
            with service.connect() as db:
                if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='mail_cursor'").fetchone():
                    db.executemany('DELETE FROM mail_cursor WHERE sid=?',[(x,) for x in set(allowed)-set(ids)])
            tmp=path.with_suffix('.tmp')
            tmp.write_text(json.dumps(ids),encoding='utf-8')
            tmp.replace(path)
            pending.clear()
            return mail_auto.settings(service,data,ids)
        now=time.monotonic()
        for k in list(pending):
            if pending[k][0]<now:
                pending.pop(k)
        if action=='preview':
            ids=students(data.get('ids'),50)
            if not ids or not set(ids)<=set(allowed):
                raise ValueError('请选择已保存的白名单学号')
            urls=data.get('urls')
            if not isinstance(urls,list) or not 1<=len(urls)<=50 or not all(isinstance(u,str) and u.startswith(('https://','http://')) for u in urls):
                raise ValueError('请在收件箱勾选 1–50 条通知')
            channel=data.get('channel')
            sender=data.get('sender','')
            if channel not in ('agent','smtp') or (channel=='smtp' and not re.fullmatch(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+',sender)):
                raise ValueError('请填写完整的企业邮箱地址')
            rows={r['url']:r for r in service.radar_rows()}
            if not set(urls)<=rows.keys():
                raise ValueError('通知不存在，请刷新')
            body='\n\n'.join(f"{r['title']}\n{r['source_name']} · {r['pub_date']}\n{r['url']}"
                             for r in (rows[u] for u in dict.fromkeys(urls)))
            token=secrets.token_urlsafe(24)
            if len(pending)>=32:
                pending.pop(next(iter(pending)))
            pending[token]=(now+300,ids,channel,sender,body,path)
            return dict(token=token,addresses=[x+DOMAIN for x in ids],body=body)
        if action!='send' or data.get('confirm') is not True:
            raise ValueError('请预览并确认')
        batch=pending.pop(data.get('token'),None)
        if not batch or batch[-1]!=path or not set(batch[1])<=set(allowed):
            raise ValueError('预览已失效，请重新预览')
        _,ids,channel,sender,body,_path=batch
        password=data.get('password','')
        if channel=='smtp' and not password:
            raise ValueError('请填写客户端专用密码')
        if not sending.acquire(False):
            raise ValueError('另一批邮件正在发送')
    results=[]
    try:
        for sid in ids:
            key=claim(service,sid,body)
            if key is None:
                results.append(sid+' · 已跳过：24 小时内已尝试相同内容，请检查发件箱')
                continue
            try:
                deliver(channel,sender,password,sid+DOMAIN,body)
                status='已提交'
            except smtplib.SMTPAuthenticationError:
                status='企业邮箱认证失败'
            except smtplib.SMTPRecipientsRefused:
                status='收件地址被拒绝'
            except ValueError as err:
                status=str(err) if str(err).startswith(('请检查','未找到')) else '结果不确定'
            except Exception:
                status='结果不确定，请检查发件箱'
            results.append(sid+' · '+status)
            finish(service,key,status)
            try:
                service.record('mail_push',channel+' · 尾号'+sid[-4:]+' · '+status)
            except Exception:
                results[-1]+='（活动日志写入失败）'
            if status not in ('已提交','收件地址被拒绝'):
                results.append(f'已停止，剩余 {len(ids)-len(results)} 人未尝试')
                break
        return dict(results=results)
    finally:
        sending.release()
