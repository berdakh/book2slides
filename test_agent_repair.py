"""Offline failure recovery: real validation, mocked provider replies, isolated projects."""
import json
import os
import unittest
from copy import deepcopy
from unittest.mock import patch

import b2s_agents as a
import b2s_batch as batch
import test_agents
from test_agents import sample


class AgentRepair(unittest.TestCase):
    def setUp(self):
        self.fixture=test_agents.Agents()
        self.addCleanup(self.fixture.doCleanups)
        self.fixture.setUp()
        self.team=self.fixture.team

    def test_curriculum_crlf_tab_and_missing_objectives(self):
        data=sample()["curriculum"]
        data.update(hook="How does a\twindow move?",sequence=["Choose a\r\nwindow"],objectives=[" "])
        before=deepcopy(data)
        self.assertTrue(self.team.store("curriculum",data,tokens=[10,20]))
        self.assertEqual(data,before)
        fixed=self.team.results["curriculum"]
        self.assertEqual(fixed["hook"],"How does a window move?")
        self.assertEqual(fixed["sequence"],["Choose a\nwindow"])
        self.assertEqual(fixed["objectives"],self.team.lesson["objectives"])
        archive=a.draft.load(self.team.folder/self.team.state["repairs"]["curriculum"]["file"])
        self.assertEqual(archive["original"],before)
        self.assertEqual(archive["repaired"],fixed)
        self.assertIn("curriculum.hook",archive["reason"])
        self.assertEqual(len(self.team.state["history"]),1)

    def test_saved_failure_recovers_without_billing_or_other_changes(self):
        f=self.fixture
        data=sample()["curriculum"]
        data["hook"]="Why\taverage?"
        self.team.state["failed_curriculum"]=dict(reason="Use nonempty plain text.",result=data)
        self.team.state["history"]=[dict(role="curriculum",model="gpt-4o-mini",tokens=[30,20])]
        self.team.save()
        other=a.Team(f.root,f.plan,2)
        other.store("curriculum",sample()["curriculum"])
        other_before=other.file.read_bytes()
        with patch("b2s_agents.call",side_effect=AssertionError("must stay offline")):
            course=batch.Course(f.root,f.plan)
            self.assertEqual(course.repaired_on_open,[(1,"curriculum")])
            repaired=course.teams[0]
            self.assertEqual(repaired.results["curriculum"]["hook"],"Why average?")
            self.assertIn("no extra API call",repaired.repair_notice("curriculum"))
            self.assertEqual(course.next_call()[1]["role"],"slides")
            self.assertEqual(course.spent,0)
            self.assertEqual(repaired.state["history"],self.team.state["history"])
            self.assertEqual(other.file.read_bytes(),other_before)
            self.assertFalse(batch.Course(f.root,f.plan).repaired_on_open)

    def test_blank_hook_and_unknown_citation_never_repaired(self):
        data=sample()["curriculum"]
        data.update(hook="  ",misconception="Tab\there")
        with self.assertRaisesRegex(a.OutputValidationError,"curriculum.hook: Use nonempty plain text"):
            self.team.store("curriculum",data)
        self.assertFalse(self.team.results)
        self.team.store("curriculum",sample()["curriculum"])
        bad=sample()["slides"]
        bad["slides"][0]["title"]="Tab\there"
        bad["slides"][0]["sources"]=["p999"]
        with self.assertRaisesRegex(a.OutputValidationError,"Unknown citation"):
            self.team.store("slides",bad)
        self.assertNotIn("slides",self.team.results)
        self.assertFalse(list(self.team.folder.glob("repair-*.json")))

    def test_saved_invalid_output_and_completed_stage_unchanged(self):
        f=self.fixture
        data=sample()["curriculum"]
        data["hook"]=""
        self.team.state["failed_curriculum"]=dict(reason="Use nonempty plain text.",result=data)
        self.team.save()
        old=self.team.file.read_bytes()
        self.assertFalse(batch.Course(f.root,f.plan).repaired_on_open)
        self.assertEqual(old,self.team.file.read_bytes())
        self.team.store("curriculum",sample()["curriculum"])
        self.team.state["failed_curriculum"]=dict(reason="Use nonempty plain text.",result=dict(data,hook="Fix\tme"))
        self.team.save()
        old=self.team.file.read_bytes()
        self.assertFalse(batch.Course(f.root,f.plan).repaired_on_open)
        self.assertEqual(old,self.team.file.read_bytes())

    def test_all_agents_keep_strict_validation(self):
        data=sample()
        data["curriculum"]["hook"]="How\tdoes a window move?"
        data["slides"]["slides"][0]["title"]="Choose\ta window"
        data["notes"]["notes"][0]=data["notes"]["notes"][0].replace("Which ","Which\t")
        data["practice"]["guide"]="Select\tand average."
        data["review"]["summary"]="Check\tthe sources."
        data["visuals"]["diagrams"][0]["note"]="Repeat."
        for role in a.ROLES:
            self.team.store(role,data[role])
        for role in ("curriculum","slides","notes","practice","review"):
            self.assertTrue(self.team.repair_notice(role))
        self.assertEqual(self.team.results,sample())
        before=self.team.file.read_bytes()
        with self.assertRaises(a.OutputValidationError):
            self.team.store("notes",dict(notes=["Same\twords","Same words"]))
        self.assertEqual(self.team.file.read_bytes(),before)

    def test_openai_fenced_json_once_and_truncation_not_retryable(self):
        job=self.team.job("curriculum")
        fixture=sample()["curriculum"]
        for content,reason in [("~~~","length"),("```json\n"+json.dumps(fixture)+"\n```","stop")]:
            response=dict(choices=[dict(finish_reason=reason,message=dict(content=content))])
            with patch.dict(os.environ,{a.OPENAI:"fake-token"},clear=True),patch("b2s_plan.post",return_value=json.dumps(response)) as send:
                result=a.call(job)
                if reason=="length":
                    self.assertIn("output token limit",result["error"])
                    self.assertFalse(result.get("invalid_output"))
                else:
                    self.assertEqual(result["result"],fixture)
                send.assert_called_once()

    def test_corrective_retry_requires_authorization_budget_and_preserves_first_failure(self):
        f=self.fixture
        course=batch.Course(f.root,f.plan)
        course.model=a.claude.PREFIX+a.claude.DEFAULT
        t,job=course.next_call(scope=(1,))
        data=sample()["curriculum"];data["hook"]=""
        with self.assertRaises(a.OutputValidationError):
            course.record(t,job,dict(result=data,tokens=[100,50]))
        ledger=course.ledger.summary()
        with self.assertRaisesRegex(ValueError,"approval"):
            course.corrective_call(t,job,1)
        with self.assertRaisesRegex(ValueError,"Paused"):
            course.corrective_call(t,job,.0000001,approved=True)
        self.assertEqual(ledger,course.ledger.summary())
        retry=course.corrective_call(t,job,10,approved=True)
        self.assertTrue(retry["repair_retry"])
        self.assertEqual(retry["payload"],job["payload"])
        self.assertEqual(retry["model"],job["model"])
        self.assertNotEqual(retry["consent"],job["consent"])
        self.assertTrue(list(t.folder.glob("failed-attempt-*.json")))
        with self.assertRaisesRegex(ValueError,"Only one"):
            course.corrective_call(t,job,10,approved=True)
        with self.assertRaises(a.OutputValidationError):
            course.record(t,retry,dict(result=data,tokens=[100,50]))
        self.assertGreater(course.spent,ledger["spent"])
        with self.assertRaisesRegex(ValueError,"Only one"):
            course.corrective_call(t,retry,10,approved=True)
        with self.assertRaisesRegex(ValueError,"Only one"):
            course.corrective_call(t,job,10,approved=True)
        self.assertFalse(t.results)
        self.assertFalse(course.teams[1].results)

    def test_corrective_success_and_transport_error_no_retry(self):
        f=self.fixture
        course=batch.Course(f.root,f.plan)
        t,job=course.next_call()
        with self.assertRaisesRegex(ValueError,"timeout"):
            course.record(t,job,dict(error="timeout"))
        with self.assertRaisesRegex(ValueError,"Only one"):
            course.corrective_call(t,job,10,approved=True)
        t,job=course.next_call()
        with self.assertRaises(a.OutputValidationError):
            course.record(t,job,dict(error="Invalid JSON",invalid_output=True,tokens=[100,50]))
        retry=course.corrective_call(t,job,10,approved=True)
        course.record(t,retry,dict(result=sample()["curriculum"],tokens=[100,50]))
        self.assertEqual(course.next_call()[1]["role"],"slides")
        self.assertEqual(batch.Course(f.root,f.plan).teams[0].results,t.results)


try:
    from PySide6.QtCore import QSettings,QTimer
    from PySide6.QtWidgets import QApplication,QCheckBox,QDialog,QMessageBox
    from b2s_gui import create_desktop_window
except ImportError:
    QApplication=None


@unittest.skipUnless(QApplication,"Qt desktop needed")
class AgentRepairGui(unittest.TestCase):
    def test_saved_failure_is_repaired_in_real_production_view(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from test_professional import scientific_fixture
        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as temp:
            project=scientific_fixture(temp)
            # Only the second lecture is unfinished; the completed first lecture must stay intact.
            prior=a.Team(project.root,project.approved(),1).file.read_bytes()
            team=a.Team(project.root,project.approved(),2)
            data=deepcopy(team.results["curriculum"])
            team.regenerate()
            data["hook"]="Square each\tamplitude?"
            team.state["failed_curriculum"]=dict(reason="Use nonempty plain text.",result=data)
            team.save()
            settings=QSettings(str(Path(temp)/"settings.ini"),QSettings.IniFormat)
            with patch("b2s_research_gui.QSettings",return_value=settings):
                w=create_desktop_window()
                try:
                    w.resize(1600,1000);w.show()
                    w.professional.tips_action.setChecked(False)
                    w.course_panel.load(project.root)
                    w.course_panel.show_production(project.root)
                    w.professional.set_mode("production")
                    app.processEvents()
                    prod=w.course_panel.production
                    prod.more_controls.setChecked(True)
                    prod.list.setCurrentRow(1)
                    prod.show_agent("curriculum")
                    app.processEvents()
                    self.assertIn("Automatically repaired locally",prod.details.toPlainText())
                    self.assertIn("Square each amplitude?",prod.details.toPlainText())
                    self.assertIn("✓",prod.stages[0].text())
                    self.assertEqual(a.Team(project.root,project.approved(),1).file.read_bytes(),prior)
                    destination=os.environ.get("B2S_REPAIR_SCREENSHOT")
                    if destination:
                        self.assertTrue(w.grab().save(destination))
                    # The extra-call option is disabled without a positive budget;
                    # it is not preselected even with a budget.
                    for budget in (0,10):
                        prod.limit.setValue(budget)
                        observations=[]
                        def inspect():
                            d=app.activeModalWidget()
                            check=next((c for c in d.findChildren(QCheckBox) if "retry" in c.text()),None)
                            if check:
                                observations.append((check.isEnabled(),check.isChecked()))
                            d.reject()
                        QTimer.singleShot(30,inspect)
                        prod.begin()
                        self.assertEqual(observations,[(bool(budget),False)])
                    # Exercise the actual Production.finish callback twice without
                    # launching a worker or contacting a provider.
                    class Signal:
                        def connect(self,fn):self.fn=fn

                    class Process:
                        instances=[]
                        def __init__(self,parent):
                            self.instances.append(self)
                            self.finished=Signal();self.errorOccurred=Signal()
                            self.readyReadStandardOutput=Signal();self.readyReadStandardError=Signal()
                            self.output=b""
                        def start(self,*_):pass
                        def write(self,data):self.job=json.loads(data)
                        def closeWriteChannel(self):pass
                        def readAllStandardOutput(self):
                            raw,self.output=self.output,b""
                            return raw
                        def deleteLater(self):pass
                        def deliver(self,reply):
                            self.output=json.dumps(reply).encode()
                            self.finished.fn()

                    prod.auto_retry=True
                    prod.active_scope=(2,)
                    t,job=prod.course.next_call(prod.limit.value(),scope=(2,))
                    prod.course.reserve(t,job,prod.limit.value())
                    with patch("b2s_batch_gui.QProcess",Process),patch("b2s_batch_gui.cloud_environment"):
                        prod.start(job,(t,job))
                        bad=dict(result={"slides":[]},tokens=[100,50])
                        Process.instances[0].deliver(bad)
                        self.assertEqual(len(Process.instances),2)
                        self.assertTrue(Process.instances[1].job["repair_retry"])
                        self.assertEqual(Process.instances[1].job["model"],job["model"])
                        Process.instances[1].deliver(bad)
                        self.assertEqual(len(Process.instances),2)
                        self.assertIsNone(prod.proc)
                        self.assertIn("Paused",prod.status.text())
                        self.assertNotIn("slides",t.results)
                        self.assertEqual(a.Team(project.root,project.approved(),1).file.read_bytes(),prior)
                finally:
                    w.confirm_on_close=False
                    with patch.object(QMessageBox,"question",return_value=QMessageBox.Discard):
                        w.close()
                    app.processEvents()


if __name__=="__main__":
    unittest.main()
