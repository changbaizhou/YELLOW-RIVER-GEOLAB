from pathlib import Path
import sys,unittest
from unittest.mock import patch
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import assistant_local as ai

class OptionalModel(unittest.TestCase):
    @patch.object(ai,'_call')
    def test_exclude_remote(self,call):
        call.return_value={'models':[{'name':'a:cloud'},{'name':'b','remote_host':'remote'},{'name':'local'}]}
        self.assertEqual(ai.models(),['local'])
        with self.assertRaises(ValueError): ai.draft('a:cloud','摘录')
        self.assertTrue(all(c.args[0]=='tags' for c in call.call_args_list))

    @patch.object(ai,'_call')
    def test_selected_snippet(self,call):
        call.side_effect=[{'models':[{'name':'local'}]},{'message':{'content':'一段转述。'}}]
        self.assertEqual(ai.draft('local','高村站'), '一段转述。')
        endpoint,payload=call.call_args.args
        self.assertEqual(endpoint,'chat')
        self.assertFalse(payload['stream'])
        self.assertIn('高村站',payload['messages'][1]['content'])
