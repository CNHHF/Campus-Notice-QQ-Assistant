import unittest, sys, tempfile, json, threading, http.client
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app, mail_push

class MailTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.s=app.Service(tmp.name)
        self.s.radar_rows=lambda:[dict(url='https://example.org/a',title='通知',source_name='教务',pub_date='2026-01-01')]
        self.ids=['00123456','12345678']
        self.call('save',ids=self.ids)
    def call(self,action,**kw):
        return mail_push.handle(self.s,dict(action=action,**kw))
    def preview(self):
        return self.call('preview',ids=self.ids,urls=['https://example.org/a'],channel='agent')['token']
    def test_invalid(self):
        for sid in ('other@example.org','00001\n','1234'):
            with self.assertRaises(ValueError):
                self.call('save',ids=[sid])
        with self.assertRaises(ValueError):
            self.call('preview',ids=['9999999'],channel='agent',urls=['https://example.org/a'])
    def test_revocation(self):
        token=self.preview()
        self.call('save',ids=[])
        with self.assertRaises(ValueError):
            self.call('send',token=token,confirm=True)
    @patch('mail_push.deliver')
    def test_individual(self,send):
        token=self.preview()
        self.call('send',token=token,confirm=True)
        self.assertEqual([c.args[3] for c in send.call_args_list],[x+mail_push.DOMAIN for x in self.ids])
        with self.assertRaises(ValueError):
            self.call('send',token=token,confirm=True)
    @patch('mail_push.smtplib.SMTP_SSL')
    def test_smtp(self,client):
        token=self.call('preview',ids=self.ids[:1],urls=['https://example.org/a'],channel='smtp',sender='me@example.org')['token']
        self.call('send',token=token,confirm=True,password='secret')
        smtp=client.return_value.__enter__.return_value
        smtp.login.assert_called_once_with('me@example.org','secret')
        self.assertEqual(str(smtp.send_message.call_args.args[0]['To']),self.ids[0]+mail_push.DOMAIN)
    @patch('mail_push.subprocess.run')
    @patch('mail_push.Path.is_file',return_value=True)
    def test_agent(self,exists,proc):
        proc.return_value.returncode=0
        proc.return_value.stdout=b'{"data":{"queued":true}}'
        result=self.call('send',token=self.preview(),confirm=True)
        self.assertIn('已提交',result['results'][0])
        self.assertIn('--confirmed',proc.call_args.args[0])
    def test_auth(self):
        server=app.ThreadingHTTPServer(('127.0.0.1',0),app.make_handler(self.s))
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        self.addCleanup(server.shutdown)
        for auth,expected in [('',401),('Bearer '+self.s.snapshot()['admin_token'],200)]:
            c=http.client.HTTPConnection(*server.server_address)
            c.request('POST','/api/mail','{"action":"list"}',{'Content-Type':'application/json','Authorization':auth})
            r=c.getresponse()
            self.assertEqual(r.status,expected)
            r.read()
            c.close()

    @patch('mail_push.deliver')
    def test_repeat_across_previews(self,send):
        for _ in range(2):
            self.call('send',token=self.preview(),confirm=True)
        self.assertEqual(send.call_count,2)
    @patch('mail_push.deliver',side_effect=TimeoutError())
    def test_uncertain(self,send):
        value=self.call('send',token=self.preview(),confirm=True)
        self.assertEqual(send.call_count,1)
        self.assertIn('不确定',value['results'][0])
        with self.s.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mail_attempt").fetchone()[0],1)
    @patch('mail_push.deliver',side_effect=mail_push.smtplib.SMTPAuthenticationError(535,b'invalid'))
    def test_auth_retry(self,send):
        for _ in range(2):
            self.call('send',token=self.preview(),confirm=True)
        self.assertEqual(send.call_count,2)
    def test_domain_guard(self):
        with self.assertRaises(ValueError):
            mail_push.deliver('agent','','','test@example.org','test')

    @patch('mail_push.agent_run')
    def test_live_authorization(self,run):
        run.return_value.returncode=3
        self.assertFalse(self.call('agent_status')['ready'])
        run.return_value.returncode=0
        run.return_value.stdout=b'{"data":{"scopes":["mail:read"]}}'
        self.assertFalse(self.call('agent_status')['ready'])
        run.return_value.stdout=b'{"data":{"scopes":["mail:send"]}}'
        self.assertTrue(self.call('agent_status')['ready'])
        run.assert_called_with(['+me'])

    @patch.dict('os.environ',{'CODEX_THREAD_ID':'development'})
    @patch('mail_push.Path.is_file',return_value=True)
    @patch('mail_push.subprocess.run')
    def test_same_desktop_identity(self,run,exists):
        run.return_value.returncode=0
        run.return_value.stdout=b'{"data":{"scopes":["mail:send"],"queued":true}}'
        self.call('agent_status')
        mail_push.deliver('agent','','','00123456@zufedfc.edu.cn','test')
        check,send=run.call_args_list
        self.assertEqual(check.args[0][0],send.args[0][0])
        self.assertEqual(check.kwargs['env'],send.kwargs['env'])
        self.assertNotIn('CODEX_THREAD_ID',send.kwargs['env'])
