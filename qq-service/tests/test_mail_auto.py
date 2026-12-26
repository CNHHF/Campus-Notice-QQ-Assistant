import sys,unittest,sqlite3,tempfile
from datetime import date
from contextlib import closing
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import app,mail_push,mail_auto

class AutoTest(unittest.TestCase):
    def setUp(self):
        temp=tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.s=app.Service(temp.name,Path(temp.name)/'test.db')
        self.s.push_filters=lambda:dict(quiet_hours=[],max_age_days=30,min_score=0,categories=[],exclude_keywords=['排除'],exclude_categories=[])
        with closing(sqlite3.connect(self.s.radar)) as db:
            db.execute('CREATE TABLE items(title,url,source_name,pub_date,category,score,is_notice)')
        self.insert('旧通知')
        self.call('add',sid='00123456')
        self.enable()
        p=patch('mail_push.deliver')
        self.send=p.start()
        self.addCleanup(p.stop)
    def call(self,action,**kw):
        return mail_push.handle(self.s,dict(action=action,**kw))
    def enable(self):
        self.call('configure',enabled=True,channel='agent',expected=self.call('list')['ids'])
    def insert(self,name):
        with closing(sqlite3.connect(self.s.radar)) as db,db:
            db.execute('INSERT INTO items VALUES(?,?,?,?,?,?,?)',(name,'https://example.org/'+name,'学校',str(date.today()),'other',1,1))
    def test_new_only(self):
        self.insert('新增')
        self.insert('排除')
        mail_auto.round_once(self.s)
        mail_auto.round_once(self.s)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[3],'00123456@zufedfc.edu.cn')
        body=self.send.call_args.args[4]
        self.assertIn('新增',body)
        self.assertNotIn('旧通知',body)
        self.assertNotIn('排除',body)
    def test_remove_and_add(self):
        self.insert('新增')
        self.call('add',sid='12345678')
        self.call('remove',sid='00123456')
        mail_auto.round_once(self.s)
        self.send.assert_not_called()
        self.insert('再新增')
        mail_auto.round_once(self.s)
        self.send.assert_called_once()
        self.assertEqual(self.send.call_args.args[3],'12345678@zufedfc.edu.cn')
    def test_pause(self):
        self.call('configure',enabled=False)
        self.insert('暂停')
        mail_auto.round_once(self.s)
        self.enable()
        mail_auto.round_once(self.s)
        self.send.assert_not_called()
    def test_duplicate_and_stale(self):
        with self.assertRaises(ValueError): self.call('add',sid='00123456')
        with self.assertRaises(ValueError): self.call('save',ids=[],expected=[])
    def test_smtp_restart(self):
        self.call('configure',enabled=True,channel='smtp',expected=['00123456'],sender='test@example.org',password='TEMP_PASSWORD')
        self.assertNotIn('TEMP_PASSWORD',(self.s.data/'mail-auto.json').read_text(encoding='utf8'))
        self.s.mail_password=''
        self.insert('等待')
        mail_auto.round_once(self.s)
        self.send.assert_not_called()
    def test_uncertain_not_replayed(self):
        self.insert('新增')
        self.send.side_effect=TimeoutError()
        mail_auto.round_once(self.s)
        mail_auto.round_once(self.s)
        self.send.assert_called_once()


    def test_provider_failure_pauses_all_until_admin_resumes(self):
        self.call('add',sid='12345678')
        self.insert('新增')
        self.send.side_effect=ValueError('请检查 Agently 授权后重新登录')
        mail_auto.round_once(self.s)
        mail_auto.round_once(self.s)
        self.send.assert_called_once()
        self.assertTrue(self.call('settings')['paused'])
        self.send.side_effect=None
        self.enable()
        mail_auto.round_once(self.s)
        self.assertEqual(self.send.call_count,3)
