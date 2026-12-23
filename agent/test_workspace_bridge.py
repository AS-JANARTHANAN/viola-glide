"""Integration tests using local fakes only."""
import os
import unittest
from types import SimpleNamespace as NS
from unittest.mock import MagicMock,patch
import workspace_bridge as bridge
import test_file_memory as suite
import file_service as service

class Chats(unittest.TestCase):
    def request(self,prior=None,reply=True,legacy=False):
        me=MagicMock()
        messages=suite.Document()
        col=MagicMock()
        chat=MagicMock()
        me.collection.side_effect=lambda name: col if name=="messages" else chat
        fs=NS(SERVER_TIMESTAMP=1, FieldFilter=lambda *x:x)
        request=col.document.return_value
        request.id="u17"
        receive=[]
        watch=MagicMock()
        col.where.return_value.on_snapshot.side_effect=lambda fn:receive.append(fn) or watch
        def send(payload):
            self.assertEqual(payload["from"],"sir")
            self.assertFalse(payload["handled"])
            base={"thread":payload["thread"],"state":"done","from":"viola","text":"wrong"}
            def push(**kwargs):
                messages.data=dict(base,**kwargs)
                receive[0]([messages],None,None)
            push(reply_to="wrong")
            push(thread="other")
            push(state="thinking")
            push(kind="update")
            if prior:push()
            if reply:push(reply_to=None if legacy else "u17",text="Correct")
        request.create.side_effect=send
        result=bridge.ask(me,fs,{"text":"Hello","thread":prior},wait=0)
        watch.unsubscribe.assert_called_once()
        return result

    def test_matching(self):
        first=self.request()
        self.assertEqual(first['answer'],'Correct')
        self.assertEqual(first,self.request(first['thread']))
        self.assertTrue(self.request(first['thread'],False)['pending'])
        self.assertIsNone(self.request(legacy=True)['thread'])
        self.assertTrue(self.request(reply=False)['pending'])

class Sharing(unittest.TestCase):
    setUp=suite.FileSuite.setUp

    def test_local_to_cloud_and_forget(self):
        with suite.fm.Index(self.folder/"files.sqlite3") as idx:
            card,_=idx.remember(b"Forest receipt 3450. OTP 634582","text/plain","bill.txt","desktop","f1")
        sha=card["sha256"]
        self.assertFalse(self.user.items)
        mock=MagicMock()
        ref=mock.collection.return_value.document.return_value
        def create(payload):
            self.assertNotIn("634582",str(payload))
            self.assertNotIn("path",payload["card"])
            self.assertNotIn("raw",payload["card"])
            with service.index() as idx:
                service.publish_card(idx,payload,"A1")
                service.publish_card(idx,payload,"A1")
                self.assertEqual(1,len(idx.find("Forest")))
                with self.assertRaises(ValueError):
                    service.publish_card(idx,dict(payload,sha="0"*64),"A2")
        ref.create.side_effect=create
        ref.get.return_value.to_dict.return_value={"state":"done"}
        with patch.dict(os.environ,VIOLA_LOCAL_MEMORY_DIR=str(self.folder)):
            self.assertIn("updated",bridge.update(mock,NS(SERVER_TIMESTAMP=1),{"op":"publish","sha":sha})["status"])
        self.assertIn("3450",service.recall_file("Forest"))
        doc=self.user.collection("file_cards").document(sha)
        doc.id=sha
        mock.collection.return_value.where.return_value.limit.return_value.get.return_value=[doc]
        rows=bridge.shared(mock,NS(FieldFilter=lambda *x:x),"Forest")["items"]
        self.assertTrue(rows[0]["shared"])
        self.assertEqual(rows[0]["sha256"],sha)
        with service.index() as idx:
            service.control(idx,sha,"forget")
            self.assertIsNone(idx.card(sha))
        with suite.fm.Index(self.folder/"files.sqlite3") as idx:
            self.assertIsNotNone(idx.card(sha))

if __name__=="__main__":
    unittest.main()
