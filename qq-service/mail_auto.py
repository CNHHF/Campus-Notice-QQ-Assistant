"""Independent mail scheduler. No QQ or model credentials required."""
import json
import sqlite3
from contextlib import closing
from datetime import datetime
import mail_push as mail


def config(service):
    path = service.data / 'mail-auto.json'
    if path.exists():
        return json.loads(path.read_text(encoding='utf8'))
    return dict(enabled=False, channel='agent', sender='', status='未开启')


def save(service, cfg):
    path = service.data / 'mail-auto.json'
    tmp = path.with_suffix('.tmp')
    tmp.write_text(json.dumps(cfg, ensure_ascii=False), encoding='utf8')
    tmp.replace(path)


def radar(service):
    db = sqlite3.connect(service.radar.resolve().as_uri()+'?mode=ro', uri=True)
    db.row_factory = sqlite3.Row
    return db


def seed(service, ids, reset=False):
    if ids:
        try:
            with closing(radar(service)) as db:
                top = db.execute('SELECT MAX(rowid) FROM items').fetchone()[0]
        except sqlite3.Error:
            top = None
        if not top:
            raise ValueError('请等首次采集完成后再开启自动推送或添加学号')
    with service.connect() as db:
        db.execute('CREATE TABLE IF NOT EXISTS mail_cursor(sid TEXT PRIMARY KEY, pos INTEGER)')
        if reset:
            db.execute('DELETE FROM mail_cursor')
        db.executemany('INSERT OR REPLACE INTO mail_cursor VALUES(?,?)', [(sid,top) for sid in ids])


def settings(service, data, allowed):
    cfg = config(service)
    if data['action']=='configure':
        if mail.sending.locked():
            raise ValueError('正在发送，请稍后再修改')
        enabled = data.get('enabled')
        if type(enabled) is not bool:
            raise ValueError('请选择是否启用')
        if enabled:
            channel = data.get('channel')
            sender = data.get('sender','').strip() if channel=='smtp' else ''
            password = data.get('password','')
            if not allowed:
                raise ValueError('请先添加学号')
            if channel not in ('agent','smtp'):
                raise ValueError('请选择发信通道')
            if channel=='smtp' and (not mail.re.fullmatch(r'[\w.+-]+@[\w.-]+\.[a-zA-Z]+',sender) or not password):
                raise ValueError('请填写企业邮箱地址和客户端专用密码')
            if not cfg['enabled']:
                seed(service,allowed,True)
            service.mail_password = password if channel=='smtp' else ''
            cfg.update(channel=channel,sender=sender,status='已开启，等待新增通知')
        else:
            service.mail_password=''
            cfg.update(status='已关闭')
        cfg.update(enabled=enabled, paused=False)
        save(service,cfg)
    if cfg['enabled'] and cfg['channel']=='smtp' and not getattr(service,'mail_password',''):
        cfg['status']='已暂停，请重新输入客户端专用密码并保存'
    return dict(ids=allowed, **cfg)


def eligible(row, filters):
    try:
        age=(datetime.now().date()-datetime.strptime((row['pub_date'] or '')[:10],'%Y-%m-%d').date()).days
    except ValueError:
        return False
    return (0<=age<=max(1,int(filters['max_age_days'] or 30))
            and row['url'].startswith(('http://','https://'))
            and float(row['score'] or 0)>=float(filters['min_score'] or 0)
            and row['category'] not in filters['exclude_categories']
            and (not filters['categories'] or row['category'] in filters['categories'])
            and not any(k in (row['title'] or '') for k in filters['exclude_keywords']))


def round_once(service):
    with mail.lock:
        cfg=config(service)
        if not cfg['enabled'] or cfg.get('paused'):
            return
        password=getattr(service,'mail_password','')
        if cfg['channel']=='smtp' and not password:
            return
        filters=service.push_filters()
        quiet=filters['quiet_hours']
        if len(quiet)==2:
            h=datetime.now().hour
            a,b=quiet
            if (a<=h<b if a<b else h>=a or h<b):
                return
        ids=mail.handle(service,{'action':'list'})['ids']
        if not ids:
            return
        with closing(radar(service)) as db:
            top=db.execute('SELECT MAX(rowid) FROM items').fetchone()[0]
        with service.connect() as db:
            positions=dict(db.execute('SELECT sid,pos FROM mail_cursor'))
        ids=[sid for sid in ids if sid not in positions or positions[sid]<(top or 0)]
    for sid in ids:
        with mail.lock:
            if config(service)!=cfg or mail.sending.locked():
                return
            if sid not in mail.handle(service,{'action':'list'})['ids']:
                continue
            with service.connect() as db:
                row=db.execute('SELECT pos FROM mail_cursor WHERE sid=?',(sid,)).fetchone()
            if not row:
                seed(service,[sid])
                continue
            with closing(radar(service)) as db:
                rows=db.execute('''SELECT rowid AS n,title,url,source_name,pub_date,score,category,is_notice
                    FROM items WHERE rowid>? ORDER BY rowid LIMIT 50''',(row[0],)).fetchall()
            if not rows:
                continue
            selected=[r for r in rows if r['is_notice'] and eligible(r,filters)]
            body='\n\n'.join(f"{r['title']}\n{r['source_name']} · {r['pub_date']}\n{r['url']}" for r in selected)
            if not mail.sending.acquire(False):
                return
        try:
            status=''
            if body:
                key=mail.claim(service,sid,body)
                if key:
                    try:
                        mail.deliver(cfg['channel'],cfg['sender'],password,sid+mail.DOMAIN,body)
                        status='已提交'
                    except mail.smtplib.SMTPAuthenticationError:
                        status='企业邮箱认证失败'
                    except mail.smtplib.SMTPRecipientsRefused:
                        status='收件地址被拒绝'
                    except ValueError as err:
                        status=str(err) if str(err).startswith(('请检查','未找到')) else '结果不确定，请核对发件箱'
                    except Exception:
                        status='结果不确定，请核对发件箱'
                    mail.finish(service,key,status)
                else:
                    status='已跳过重复或未确认的邮件'
                cfg['status']=datetime.now().strftime('%m-%d %H:%M')+' · 尾号'+sid[-4:]+' · '+status
                # Pause the whole queue on provider failures. Never replay an ambiguous submission.
                retry_after_auth = status.startswith(('请检查 Agently 授权','未找到','企业邮箱认证失败'))
                if status not in ('已提交','收件地址被拒绝','已跳过重复或未确认的邮件'):
                    cfg.update(paused=True, status='已暂停 · '+cfg['status']+'，核对后保存设置恢复')
                with mail.lock:
                    save(service,cfg)
                service.record('mail_auto',cfg['status'])
                if retry_after_auth:
                    return
            with service.connect() as db:
                db.execute('UPDATE mail_cursor SET pos=? WHERE sid=?',(rows[-1]['n'],sid))
            if cfg.get('paused'):
                return
        finally:
            mail.sending.release()


def worker(service):
    while not service.stop.is_set():
        try:
            round_once(service)
        except Exception:
            try:
                service.record('mail_error','邮件检查失败，请检查采集库和本地设置')
            except Exception:
                pass
        service.stop.wait(60)
