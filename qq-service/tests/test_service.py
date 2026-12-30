import importlib.util
import json
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from contextlib import closing
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

path = Path(__file__).resolve().parents[1] / 'app.py'
sys.path.insert(0, str(path.parent))
spec = importlib.util.spec_from_file_location('campus_notice_email', path)
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class FakeMailer:
    sent_messages = []
    fail_with = None

    def __init__(self, smtp_cfg, timeout=20):
        self.smtp_cfg = smtp_cfg
        self.timeout = timeout

    def __enter__(self):
        return self

    def __exit__(self, *_):
        pass

    def send(self, msg):
        if FakeMailer.fail_with is not None:
            raise FakeMailer.fail_with
        FakeMailer.sent_messages.append(msg)


class ServiceTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.base = Path(self.temp.name)
        self.radar = self.base / 'radar.db'
        with closing(sqlite3.connect(self.radar)) as db, db:
            db.execute(
                'CREATE TABLE items(url TEXT PRIMARY KEY,title TEXT,digest TEXT,body TEXT,source_name TEXT,pub_date TEXT,deadline TEXT,category TEXT,category_name TEXT,audience TEXT,first_seen TEXT,score REAL)'
            )
        self.insert('old', '既有奖学金通知')
        self.service = app.Service(self.base / 'runtime', self.radar)
        policy_patch = patch.object(app, 'read_policy', return_value={'email_push_paused': False})
        policy_patch.start()
        self.addCleanup(policy_patch.stop)
        self.service.model_key = lambda: ''
        self.service.save_config(
            {
                'model': 'deepseek-flash',
                'smtp': {
                    'enabled': True,
                    'host': 'smtp.example.com',
                    'port': 465,
                    'security': 'ssl',
                    'username': 'notice@example.com',
                    'password': 'secret-smtp-password',
                    'sender_email': 'notice@example.com',
                    'sender_name': '东方知讯测试',
                    'public_base_url': 'https://notice.example.edu.cn',
                },
            }
        )
        FakeMailer.sent_messages = []
        FakeMailer.fail_with = None
        self.mailer_patch = patch.object(app, 'SMTPMailer', FakeMailer)
        self.mailer_patch.start()
        self.addCleanup(self.mailer_patch.stop)
        self.service.probe = lambda: {'connected': True, 'message': 'SMTP 已就绪'}
        self.service.stop.wait = lambda _: False
        self.service.push_filters = lambda: {
            'exclude_categories': ['jobstart'],
            'exclude_keywords': ['招聘'],
            'max_age_days': 30,
            'categories': [],
            'min_score': 0,
            'quiet_hours': [],
        }
        self.sent = FakeMailer.sent_messages
        self.service.upsert_subscriber(
            {'email': 'student@example.com', 'label': '测试学生', 'sources': ['学院'], 'enabled': True}
        )

    def tearDown(self):
        self.temp.cleanup()

    def insert(self, url, title, date=None, category='money', source_name='学院'):
        date = datetime.now().strftime('%Y-%m-%d') if date is None else date
        with closing(sqlite3.connect(self.radar)) as db, db:
            db.execute(
                'INSERT INTO items VALUES(?,?,?,?,?,?,?,?,?,?,?,?)',
                ('https://school.example/' + url, title, '摘要', '正文', source_name, date, '', category, '分类', '学生', app.stamp(), 1),
            )

    def statuses(self):
        with self.service.connect() as db:
            return {r['title']: r['status'] for r in db.execute('SELECT title,status FROM email_deliveries')}

    def test_new_subscriber_baseline_and_title_dedup(self):
        self.service.push_round()
        self.assertEqual(self.sent, [])
        self.insert('new-a', '新的评优通知')
        self.insert('new-b', '新的评优通知')
        self.service.push_round()
        self.service.push_round()
        self.assertEqual(len(self.sent), 1)
        body = self.sent[0].get_body(preferencelist=('plain',)).get_content()
        self.assertIn('https://school.example/', body)
        self.assertIn('https://notice.example.edu.cn/subscribe?unsubscribe=', body)

    def test_department_subscription_filters_push_round(self):
        self.service.upsert_subscriber(
            {'email': 'dept@example.com', 'label': '教务订阅', 'sources': ['教务管理部'], 'enabled': True}
        )
        self.insert('n1', '选课通知', source_name='教务管理部', category='teachrun')
        self.insert('n2', '后勤通知', source_name='后勤基建部', category='life')
        self.service.push_round()
        recipients = [m['To'] for m in self.sent]
        self.assertEqual(recipients, ['dept@example.com'])
        self.assertIn('选课通知', self.sent[0]['Subject'])

    def test_filters_hold_archives_unknown_dates_and_jobs(self):
        self.insert('archive', '历史通知', date='2016-01-01')
        self.insert('unknown', '未知日期通知', date='')
        self.insert('future', '未来通知', date=(datetime.now() + timedelta(days=3)).strftime('%Y-%m-%d'))
        self.insert('job', '招聘活动通知')
        self.insert('category', '企业活动', category='jobstart')
        self.insert('good', '正常新通知')
        self.service.push_round()
        self.assertEqual(len(self.sent), 1)
        self.assertIn('正常新通知', self.sent[0]['Subject'])

    def test_timeout_is_not_retried_and_survives_restart(self):
        self.insert('new', '不确定送达通知')
        FakeMailer.fail_with = app.AmbiguousEmailDelivery('timeout')
        self.service.push_round()
        self.assertEqual(self.statuses()['不确定送达通知'], 'uncertain')
        FakeMailer.fail_with = None
        self.service.push_round()
        self.assertEqual(self.sent, [])
        restarted = app.Service(self.base / 'runtime', self.radar)
        with restarted.connect() as db:
            self.assertEqual(
                db.execute("SELECT status FROM email_deliveries WHERE title='不确定送达通知'").fetchone()[0],
                'uncertain',
            )

    def test_crash_in_flight_is_uncertain(self):
        with self.service.connect() as db:
            db.execute(
                "INSERT INTO email_deliveries(email,fingerprint,title,url,source_name,subject,status,updated) VALUES('student@example.com','crash','中断','url','学院','subj','sending',?)",
                (app.stamp(),),
            )
        app.Service(self.base / 'runtime', self.radar)
        self.assertEqual(self.statuses()['中断'], 'uncertain')

    def test_explicit_failure_can_retry_up_to_limit(self):
        self.insert('new', '明确失败通知')
        FakeMailer.fail_with = app.EmailDeliveryFailure('rejected')
        self.service.push_round()
        self.assertEqual(self.statuses()['明确失败通知'], 'failed')
        FakeMailer.fail_with = None
        self.service.push_round()
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.statuses()['明确失败通知'], 'sent')

    def test_secret_never_in_public_state(self):
        cfg = self.service.snapshot()
        cfg['deepseek_key'] = 'secret-deepseek-value'
        self.service.save_config(cfg)
        output = json.dumps(self.service.public_state(), ensure_ascii=False)
        self.assertNotIn(self.service.config['admin_token'], output)
        self.assertNotIn('secret-smtp-password', output)
        self.assertNotIn('secret-deepseek-value', output)
        self.assertTrue(self.service.public_state()['config']['smtp']['password_configured'])

    def test_student_otp_subscribe_update_and_unsubscribe_flow(self):
        res = self.service.student_send_code('alice@example.com', '10.1.15.20')
        self.assertTrue(res['ok'])
        self.assertEqual(len(self.sent), 1)
        code_body = self.sent[0].get_body(preferencelist=('plain',)).get_content()
        code = [w for w in code_body.split() if w.isdigit() and len(w) == 6]
        self.assertFalse(code)  # code has prefix "验证码为：123456"
        import re

        m = re.search(r'([0-9]{6})', code_body)
        self.assertIsNotNone(m)
        otp = m.group(1)

        with self.assertRaises(ValueError):
            self.service.student_send_code('alice@example.com', '10.1.15.20')  # 60s cooldown
        with self.assertRaises(ValueError):
            self.service.student_verify_code('alice@example.com', '000000')

        verified = self.service.student_verify_code('alice@example.com', otp)
        self.assertFalse(verified['subscribed'])
        with self.assertRaises(ValueError):
            self.service.student_subscribe(verified['verified_token'], 'alice@example.com', ['不存在的部门'])

        saved = self.service.student_subscribe(verified['verified_token'], 'alice@example.com', ['教务管理部', '信息与人工智能学院'], '爱丽丝')
        self.assertTrue(saved['ok'])
        self.assertTrue(saved['confirmation_sent'])
        self.assertEqual(len(self.sent), 2)

        with self.service.connect() as db:
            token = db.execute("SELECT unsubscribe_token FROM subscribers WHERE email='alice@example.com'").fetchone()[0]
        info = self.service.student_unsubscribe_info(token)
        self.assertTrue(info['enabled'])
        self.assertIn('***', info['email_masked'])

        unsub = self.service.student_unsubscribe(token=token)
        self.assertTrue(unsub['ok'])
        self.insert('after-unsub', '退订后通知', source_name='教务管理部')
        self.sent.clear()
        self.service.push_round()
        self.assertEqual(self.sent, [])

    def test_manual_batch_supports_fifty_notices_and_resend_confirmation(self):
        urls = []
        for i in range(50):
            self.insert('batch' + str(i), '批量通知' + str(i))
            urls.append('https://school.example/batch' + str(i))
        targets = [{'kind': 'email', 'id': 'student@example.com'}]
        result = self.service.manual_preview({'urls': urls, 'targets': targets})
        self.assertEqual(len(result['items']), 50)
        self.assertEqual(self.sent, [])
        with self.assertRaises(ValueError):
            self.service.manual_preview({'urls': urls + ['https://school.example/old'], 'targets': targets})

        single = self.service.manual_preview({'urls': ['https://school.example/old'], 'targets': targets})
        batch = single['batch']
        with patch.object(app.threading, 'Thread') as thread:
            self.service.manual_send(batch)
            self.service.manual_send(batch)
            self.assertEqual(thread.call_count, 1)
        self.service.manual_worker(batch)
        self.assertEqual(len(self.sent), 1)
        second = self.service.manual_preview({'urls': ['https://school.example/old'], 'targets': targets})
        self.assertEqual(second['items'][0]['status'], 'wait_resend')
        with self.assertRaises(ValueError):
            self.service.manual_send(second['batch'])

    def test_search_source_date_and_pagination(self):
        self.insert('start', '筛选通知', '2026-10-01')
        self.insert('end', '筛选通知', '2026-10-15', source_name='信息技术部')
        self.insert('outside', '筛选通知', '2026-09-30')
        self.insert('unknown', '筛选通知', '')
        found = self.service.search(['筛选'], source='学院', start='2026-10-01', end='2026-10-15')
        self.assertEqual([r['url'].split('/')[-1] for r in found], ['start'])
        found = self.service.search(['筛选'], source='信息技术部', start='2026-10-15', end='2026-10-15')
        self.assertEqual(len(found), 1)
        self.assertEqual(self.service.search([], source="学院' OR 1=1 --"), [])
        for args in [{'start': '2026-11-01', 'end': '2026-10-01'}, {'start': '2026-02-30'}]:
            with self.assertRaises(ValueError):
                self.service.search([], **args)


class HTTPTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = app.Service(Path(self.temp.name) / 'runtime', Path(self.temp.name) / 'missing.db')
        self.service.probe = lambda: {'connected': False, 'message': '尚未配置 SMTP 发信邮箱'}
        self.server = app.ThreadingHTTPServer(('127.0.0.1', 0), app.make_handler(self.service))
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()
        self.url = f'http://127.0.0.1:{self.server.server_port}'

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join()
        self.temp.cleanup()

    def request(self, path, payload=None, headers=None):
        req = urllib.request.Request(
            self.url + path,
            data=None if payload is None else json.dumps(payload).encode(),
            headers=headers or {},
        )
        try:
            with urllib.request.urlopen(req) as r:
                raw = r.read()
                ctype = r.headers.get('Content-Type', '')
                return r.status, json.loads(raw) if 'json' in ctype else raw.decode('utf-8')
        except urllib.error.HTTPError as e:
            return e.code, json.load(e)

    def test_student_portal_is_public_and_admin_requires_auth(self):
        status, html = self.request('/subscribe')
        self.assertEqual(status, 200)
        self.assertIn('校园通知邮件订阅', html)
        status, meta = self.request('/api/student/meta')
        self.assertEqual(status, 200)
        self.assertGreaterEqual(len(meta['sources']), 20)

        self.assertEqual(self.request('/api/state')[0], 401)
        self.assertEqual(self.request('/api/subscribers')[0], 401)
        self.assertEqual(self.request('/workbench/')[0], 401)
        self.assertEqual(self.request('/api/manual/preview', {}, {'Content-Type': 'application/json'})[0], 401)
        self.assertEqual(self.request('/api/qq-console/state')[0], 401)
        self.assertEqual(self.request('/api/weixin/qr')[0], 401)

        h = {'Authorization': 'Bearer ' + self.service.snapshot()['admin_token']}
        self.assertEqual(self.request('/api/qq-console/state', headers=h)[0], 404)
        self.assertEqual(self.request('/api/weixin/qr', headers=h)[0], 404)
        status, result = self.request('/api/state', headers=h)
        self.assertEqual(status, 200)
        self.assertFalse(result['radar']['ready'])

    def test_cross_site_modification_and_loopback_dns_rebinding(self):
        cfg = self.service.snapshot()
        host = f'127.0.0.1:{self.server.server_port}'
        h = {
            'Authorization': 'Bearer ' + cfg['admin_token'],
            'Content-Type': 'application/json',
            'Origin': 'https://foreign.example',
        }
        self.assertEqual(self.request('/api/config', {'model': 'deepseek-flash'}, h)[0], 403)
        h['Origin'] = f'https://{host}'
        self.assertEqual(self.request('/api/config', {'model': 'deepseek-flash'}, h)[0], 200)
        self.assertEqual(self.request('/api/state', headers={'Host': 'evil.example'})[0], 403)


if __name__ == '__main__':
    unittest.main()
