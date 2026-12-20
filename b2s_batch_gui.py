"""Plan, resume, review and export a complete course from an approved outline."""
import json
import sys
from base64 import b64encode
from pathlib import Path
from PySide6.QtCore import QProcess,QUrl,Qt
from PySide6.QtGui import QDesktopServices
from PySide6.QtWidgets import (QDialog,QVBoxLayout,QComboBox,QDoubleSpinBox,QLineEdit,QListWidget,
                               QPlainTextEdit,QProgressBar,QMessageBox,QCheckBox,QPushButton)
from b2s_gui import label,box,button,cloud_environment
from b2s_textbook_gui import enable_dialog_maximize
import b2s_agents as a
import b2s_batch as batch
import b2s_price as price
import b2s_claude as claude


class Production(QDialog):
    def __init__(self,host,plan, *, embedded=False, selected=1, on_update=None):
        super().__init__(host)
        self.host=host
        self.embedded=embedded
        if not embedded:enable_dialog_maximize(self)
        self.on_update=on_update
        self.active_scope=None
        self.pause_requested=False
        self.auto_retry=False
        self.selected=max(1, min(selected, len(plan["lessons"])))
        self.chapters=batch.book.hierarchy(plan)
        self.chapter_numbers={n:g["lectures"] for g in self.chapters for n in g["lectures"]}
        self.course=batch.Course(host.root,plan)
        self.proc=None
        self.destination=None
        self.intermediate_destination=None
        self.session_path=self.course.base/"session.json" if embedded else None
        self.saved_scope,self.selected,self.saved_smart=self.saved_session(self.selected)
        self.provider_path=self.course.root/"production-provider.json" if embedded else None
        self.setObjectName("base")
        self.setWindowTitle("Course production")
        self.resize(1340,810)
        layout=QVBoxLayout(self)
        layout.setContentsMargins(*((8,8,8,8) if embedded else (20,18,20,18)))
        layout.setSpacing(8 if embedded else 14)
        top=box(layout,horizontal=True)
        top.addWidget(label("Course production","heading"))
        if not embedded:
            top.addWidget(label("BOOK2SLIDES    /    3.0","eyebrow"),1)
            top.addWidget(label(host.design_text(),"badge"))
        else:
            top.addStretch()
        metrics=box(layout,horizontal=True)
        self.metrics=[]
        metric_cards=[]
        for name in ("LECTURES","AGENTS COMPLETED","SCOPE CALLS REMAINING" if embedded else "CALLS REMAINING","SCOPE ESTIMATE" if embedded else "ESTIMATED REMAINING","PRODUCTION SPEND"):
            card=box(metrics,"card",pad=6 if embedded else 14,gap=5,stretch=1)
            card.addWidget(label(name,"eyebrow",embedded))
            value=label("","section")
            card.addWidget(value)
            self.metrics.append(value)
            metric_cards.append(card.parentWidget())
        main=box(layout,horizontal=True,stretch=1)
        left=box(main,"card",pad=8 if embedded else 16,stretch=5)
        left.addWidget(label("APPROVED SEQUENCE","eyebrow"))
        if embedded:
            self.lecture_search = QLineEdit()
            self.lecture_search.setPlaceholderText("Find a lecture or chapter…")
            self.lecture_search.setAccessibleName("Find a lecture or chapter")
            self.lecture_search.setClearButtonEnabled(True)
            left.addWidget(self.lecture_search)
        self.list=QListWidget()
        if embedded:
            self.lecture_search.textChanged.connect(self.filter_lectures)
        if not embedded:
            self.list.setStyleSheet("QListWidget{border:0} QListWidget::item{padding:11px 4px} QListWidget::item:selected{background:#dcf5ec;color:#00675e}")
        left.addWidget(self.list,1)
        if embedded:
            self.scope=QComboBox()
            self.scope.addItems(["Selected lecture", "Selected chapter", "Whole course"])
            self.scope.setCurrentIndex(self.saved_scope)
            left.addWidget(label("Generation scope","eyebrow"))
            left.addWidget(self.scope)
            self.scope_summary = label("", "muted", True)
            left.addWidget(self.scope_summary)
            self.regenerate_btn=button("Reset selected lecture…",self.regenerate_selected)
        # Provider selection stays visible even when advanced production tools are hidden.
        left.addWidget(label("AI provider","eyebrow"))
        self.provider=QComboBox()
        self.provider.addItems(["Agent Studio settings","OpenAI API","Claude AI API"])
        self.provider.setAccessibleName("AI provider")
        self.provider.setToolTip("Choose Claude or OpenAI for remaining requests. Completed work and billing records are preserved.")
        self.model=QLineEdit()
        self.model.setPlaceholderText("Model ID")
        self.model.setAccessibleName("AI model ID")
        self.model.setToolTip("Model name used for remaining calls; never paste an API key here.")
        left.addWidget(self.provider)
        left.addWidget(self.model)
        advanced = box(left, gap=8) if embedded else left
        if embedded:advanced.addWidget(self.regenerate_btn)
        advanced.addWidget(label("Model and budget","section" if embedded else "eyebrow"))
        self.smart=QCheckBox("Use lower-cost models for planning and assessment")
        self.smart.setChecked(self.saved_smart)
        advanced.addWidget(self.smart)
        self.smart.toggled.connect(self.refresh)
        row=box(advanced,horizontal=True)
        row.addWidget(label("Project production budget · USD","muted"),1)
        self.limit=QDoubleSpinBox()
        self.limit.setDecimals(3)
        self.limit.setRange(0,10000)
        self.limit.setSpecialValueText("No limit")
        self.limit.setValue(self.course.ledger.limit)
        self.limit.valueChanged.connect(self.course.ledger.set_limit)
        row.addWidget(self.limit)
        advanced.addWidget(label("Budget persists across restarts; production only. Estimates and interrupted reservations may differ from provider bills.","muted",True))
        right=box(main,"card",stretch=8,pad=8 if embedded else 16)
        bar=box(right,horizontal=True)
        self.heading=label("","section",True)
        bar.addWidget(self.heading,1)
        self.studio=button("Inspect in Agent Studio",self.inspect)
        bar.addWidget(self.studio)
        self.stages=[]
        self.agent_role=None
        self.single_stage=False
        self.task=None
        grid=box(right,horizontal=True,gap=5)
        for role in a.ROLES:
            status=button(a.NAMES[role],lambda r=role:self.show_agent(r)) if embedded else label("","muted",True)
            if embedded:status.setToolTip("Inspect "+a.NAMES[role]+" result and retry options")
            grid.addWidget(status,1)
            self.stages.append(status)
        self.details=QPlainTextEdit()
        self.details.setReadOnly(True)
        if not embedded:
            self.details.setStyleSheet("background:#f4f8fa;border:0;padding:8px;font-size:14px")
        right.addWidget(self.details,1)
        if embedded:
            actions=box(right,horizontal=True,gap=6)
            self.agent_summary=button("Lecture overview",self.show_overview)
            self.retry_btn=button("Run / retry selected agent…",self.run_agent,"main")
            actions.addWidget(self.agent_summary);actions.addWidget(self.retry_btn)
            self.retry_btn.setEnabled(False)
        self.findings=label("","muted",True)
        right.addWidget(self.findings)
        if embedded:
            self.more_controls = QCheckBox("Show production tools")
            self.more_controls.setToolTip("Show model routing, the budget, agent controls and detailed metrics.")
            top.addWidget(self.more_controls)
            secondary = [advanced.parentWidget(), self.studio, grid.parentWidget(),
                         actions.parentWidget(), self.findings, *metric_cards[:2]]
            def show_tools(visible):
                for widget in secondary:
                    widget.setVisible(visible)
                if not visible:
                    self.show_overview()
            self.more_controls.toggled.connect(show_tools)
            for widget in secondary:
                widget.hide()
        bottom=box(layout,"card",pad=12,gap=8)
        self.status=label("Review the plan and cost before sending any requests.","muted",True)
        bottom.addWidget(self.status)
        self.progress=QProgressBar()
        self.progress.setMaximumHeight(14)
        self.progress.setTextVisible(False)
        bottom.addWidget(self.progress)
        actions=box(bottom,horizontal=True)
        self.close_btn=button("Close",self.reject)
        self.cancel=button("Stop",self.stop)
        self.files=button("Open materials",self.open_folder)
        self.partial_files=button("Open intermediate export",self.open_intermediate_folder)
        self.partial_files.setToolTip("Open the most recent intermediate snapshot; earlier exports remain on disk.")
        self.run=button("Review and run / resume",self.begin,"main")
        self.pause_btn=button("Pause after call",self.pause)
        if not embedded:
            self.pause_btn.hide()
        self.partial=button("Export available slides…",self.release_intermediate,"dark")
        self.partial.setToolTip("Export saved slide drafts without waiting for notes, visuals, assessment or review. No AI calls.")
        self.publish=button("Export course",self.release,"dark")
        self.video=button("Produce videos",self.videos,"main")
        export_links=box(bottom,horizontal=True,gap=6)
        self.export_links=export_links.parentWidget()
        export_links.addWidget(self.files)
        export_links.addWidget(self.partial_files)
        export_links.addStretch()
        for b in (self.close_btn,self.cancel,self.pause_btn):
            actions.addWidget(b)
        if embedded:
            self.close_btn.hide()
        actions.addStretch()
        for b in (self.run,self.partial,self.publish,self.video):
            actions.addWidget(b)
        if embedded:
            self.run.setText("Review and run / resume")
            self.run.setToolTip("Review the estimated cost, then start or resume the selected scope.")
        self.list.currentRowChanged.connect(self.selection_changed)
        if embedded:
            self.scope.currentIndexChanged.connect(self.refresh)
            self.scope.currentIndexChanged.connect(self.remember_session)
            self.smart.toggled.connect(self.remember_session)
        self.model.editingFinished.connect(self.commit_model)
        self.provider.currentIndexChanged.connect(self.route)
        if embedded:
            index,model=self.saved_provider()
            self.provider.blockSignals(True)
            self.provider.setCurrentIndex(index)
            self.provider.blockSignals(False)
            self.route(index,model,remember=False)
        elif getattr(host,"provider",None) and host.provider.currentData()=="claude" and not any(t.results for t in self.course.teams):
            self.provider.setCurrentIndex(2)
        else:
            self.route(0)
        if self.course.repaired_on_open:
            self.status.setText(f"Automatically repaired {len(self.course.repaired_on_open)} saved stage(s). No additional API calls.")

    def saved_session(self, selected):
        if self.session_path:
            try:
                data=a.draft.load(self.session_path)
                scope,number,smart=data["scope"],data["lecture"],data.get("smart",False)
                if type(scope) is int and 0<=scope<=2 and type(number) is int and 1<=number<=len(self.course.teams) and type(smart) is bool:
                    return scope,number,smart
            except (OSError,ValueError,KeyError,TypeError):
                pass
        return 1,selected,False

    def remember_session(self,*_):
        if self.session_path:
            try:
                from b2s_course import atomic
                atomic(self.session_path,a.encode(dict(scope=self.scope.currentIndex(),
                                                     lecture=self.selected,smart=self.smart.isChecked())))
            except OSError:
                self.status.setText("Checkpoints remain saved; unable to remember the current scope.")

    def saved_provider(self):
        """Project preference is only a provider/model ID, never a credential."""
        if self.provider_path:
            try:
                data=json.loads(self.provider_path.read_text(encoding="utf-8"))
                index=("agents","openai","claude").index(data["provider"])
                model=data["model"]
                if not isinstance(model,str):raise ValueError("Invalid model")
                if index:
                    expected=claude.KEY if index==2 else a.OPENAI
                    if a.provider((claude.PREFIX if index==2 else "")+model)!=expected:
                        raise ValueError("Provider and model do not match")
                return index,model if index else ""
            except (OSError,ValueError,KeyError,TypeError):
                pass
        return 2,claude.DEFAULT

    def remember_provider(self):
        if not self.provider_path or self.proc:return
        index=self.provider.currentIndex()
        model=self.model.text().strip() if index else ""
        try:
            if index:
                expected=claude.KEY if index==2 else a.OPENAI
                if a.provider((claude.PREFIX if index==2 else "")+model)!=expected:return
            from b2s_course import atomic
            atomic(self.provider_path,json.dumps(dict(provider=("agents","openai","claude")[index],model=model)))
        except (ValueError,TypeError,IndexError):
            return  # Invalid model stays in the editable field, not the project preference.
        except OSError:
            self.status.setText("Provider selected for this session; could not save the project preference.")

    def commit_model(self):
        self.refresh()
        self.remember_provider()

    def filter_lectures(self, text):
        query = text.casefold().split()
        for index in range(self.list.count()):
            item = self.list.item(index)
            item.setHidden(not all(word in item.data(Qt.UserRole) for word in query))

    def scope_numbers(self):
        if not self.embedded or self.scope.currentIndex()==2:
            return None
        number=max(1,self.list.currentRow()+1 if self.list.count() else self.selected)
        return (number,) if self.scope.currentIndex()==0 else tuple(self.chapter_numbers[number])

    def selection_changed(self,i):
        if i<0:
            return
        previous=self.selected
        self.selected=i+1
        if not self.proc:self.remember_session()
        if self.embedded and not self.proc and hasattr(self.host,"select_from_production"):
            self.host.select_from_production(self.selected)
        if self.embedded and not self.proc and (
                self.scope.currentIndex()==0 or
                self.scope.currentIndex()==1 and self.chapter_numbers[previous]!=self.chapter_numbers[self.selected]):
            self.refresh()
        else:
            self.select(i)

    def choose_lecture(self, number):
        if not self.proc and 1<=number<=len(self.course.teams):
            self.list.setCurrentRow(number-1)

    def regenerate_selected(self):
        if self.proc or not self.embedded:
            return
        team=self.course.teams[self.selected-1]
        if QMessageBox.question(self,"Regenerate lecture",
              f"Archive the current results for {team.lesson['title']} and reset only this lecture? "
              "New requests will need a separate approval and may incur charges.")!=QMessageBox.Yes:
            return
        backup=team.regenerate()
        self.scope.setCurrentIndex(0)
        self.refresh()
        self.status.setText("Prior results archived; review and approve the new lecture requests."
                            if backup else "This lecture is already unfinished.")

    def pause(self):
        if self.proc and self.task:
            self.pause_requested=True
            self.pause_btn.setEnabled(False)
            self.status.setText("Pausing after the current request completes…")

    def route(self,i,model=None,remember=True):
        self.model.setVisible(bool(i))
        self.model.setText(["","gpt-4o-mini",claude.DEFAULT][i] if model is None else model)
        self.refresh()
        if remember:self.remember_provider()

    def refresh(self):
        if self.proc:
            return
        i=self.provider.currentIndex()
        self.course.model=None if not i else (claude.PREFIX if i==2 else "")+self.model.text().strip()
        self.course.smart=self.smart.isChecked() and bool(i)
        self.estimates=None
        try:
            if i:
                a.provider(self.course.model)
                if i==1 and claude.active(self.course.model):
                    raise ValueError("Choose Claude for this model.")
            self.estimates=self.course.forecast(self.scope_numbers())
        except (ValueError,KeyError,TypeError) as exc:
            self.status.setText(str(exc))
        self.destination=self.course.latest(self.host.design())
        self.intermediate_destination=self.course.latest_intermediate()
        self.update_view()

    def update_view(self):
        teams=self.course.teams
        chapters=batch.book.hierarchy(self.course.plan)
        chapter_by_lecture={n:g["title"] for g in chapters for n in g["lectures"]}
        slide_count=sum(len(t.state.get("edited",t.results.get("slides",{}).get("slides",[]))) for t in teams)
        self.flags=batch.audit(teams)
        coverage=batch.book.coverage(self.course.plan,teams)
        ledger=self.course.ledger.summary()
        self.findings.setText(f'{len(chapters)} chapters · {slide_count} slides · {coverage["covered"]}/{coverage["total"]} passages cited · {sum(map(len,self.flags.values()))} review items · {ledger["uncertain"]} estimated/uncertain calls · {ledger["unknown"]} unpriced calls. Citations are not proof of teaching accuracy.')
        idx=self.selected-1
        self.list.blockSignals(True)
        self.list.clear()
        for t in teams:
            flag="   • Review" if self.flags.get(t.number) else ""
            self.list.addItem(f'{t.number:02}    {t.lesson["title"][:35]}     {len(t.results)}/6{flag}' + ("\n"+chapter_by_lecture[t.number][:48] if self.course.plan.get("model")=="offline-book" else ""))
            if self.embedded:
                item = self.list.item(self.list.count() - 1)
                title, chapter = t.lesson["title"], chapter_by_lecture[t.number]
                item.setData(Qt.UserRole, f"{t.number:02} {t.number} {title} {chapter}".casefold())
                item.setToolTip(f"{t.number:02} · {title}\n{chapter}")
        self.list.setCurrentRow(idx)
        if self.embedded:
            self.filter_lectures(self.lecture_search.text())
        self.list.blockSignals(False)
        self.select(idx)
        all_left=len(self.course.pending())
        scope=self.active_scope if self.active_scope is not None else self.scope_numbers()
        left=len(self.course.pending(scope))
        if self.embedded:
            count = len(teams) if scope is None else len(scope)
            selected = teams[idx].lesson["title"]
            scope_name = f"{count} lecture{'s' if count != 1 else ''}"
            if self.scope.currentIndex() == 1:
                scope_name = f"{chapter_by_lecture[self.selected]} · {scope_name}"
            members = teams if scope is None else [teams[n - 1] for n in scope]
            self.scope_summary.setToolTip("\n".join(f"{t.number:03}  {t.lesson['title']}" for t in members)
                                          if scope is not None and len(scope) > 1 else "")
            if self.scope.currentIndex() == 0:
                scope_name = f"Lecture {self.selected} · {selected}"
            calls = f"{left} pending call{'s' if left != 1 else ''}" if left else "No pending calls"
            self.scope_summary.setText(f"{scope_name} · {calls}")
        total=len(teams)*len(a.ROLES)
        self.progress.setRange(0,total)
        self.progress.setValue(total-all_left)
        remaining=[e for n,r,e in self.estimates or [] if r not in teams[n-1].results]
        for widget,value in zip(self.metrics,[len(teams),f"{total-all_left} / {total}",left,price.total(remaining) if self.estimates is not None else "Check model",price.dollars(self.course.spent)]):
            widget.setText(str(value))
        self.controls()

    def controls(self):
        idle=self.proc is None
        for b in (self.close_btn,self.studio,self.provider,self.model,self.limit,self.smart):
            b.setEnabled(idle)
        if self.embedded:
            for widget in (self.list,self.lecture_search,self.scope,self.regenerate_btn):
                widget.setEnabled(idle)
            self.pause_btn.setVisible(not idle and bool(self.task))
            self.files.setVisible(bool(self.destination))
            self.video.setVisible(bool(self.destination))
            self.pause_btn.setEnabled(not self.pause_requested)
            if hasattr(self,"retry_btn"):
                self.retry_btn.setEnabled(idle and bool(self.agent_role) and all(r in self.course.teams[self.selected-1].results for r in a.DEPS.get(self.agent_role,())))
        self.run.setEnabled(idle and bool(self.estimates) and bool(self.course.pending(self.scope_numbers())))
        self.publish.setEnabled(idle and not self.course.pending())
        self.partial.setEnabled(idle and bool(self.course.available()))
        self.partial_files.setVisible(bool(self.intermediate_destination))
        self.files.setVisible(bool(self.destination))
        self.export_links.setVisible(bool(self.destination or self.intermediate_destination))
        self.partial_files.setEnabled(idle and bool(self.intermediate_destination))
        self.partial.setToolTip(f"Export saved slides from {len(self.course.available())} of {len(self.course.teams)} lectures. No AI calls; unfinished stages are marked.")
        for b in (self.video,self.files):
            b.setEnabled(idle and bool(self.destination))
        self.cancel.setVisible(not idle)
        if self.on_update:
            self.on_update()

    def select(self,i):
        if i<0:
            return
        t=self.course.teams[i]
        self.heading.setText(t.lesson["title"])
        for k,widget in zip(a.ROLES,self.stages):
            done=k in t.results
            running=bool(self.proc and self.task and self.task[0].number==t.number and self.task[1]["role"]==k)
            failed=bool(t.state.get("failed_"+k))
            widget.setText(("▶ " if running else "! " if failed else "✓ " if done else "○ ")+a.NAMES[k].replace(" ","\n") if self.embedded else ("✓ " if done else "○ ")+a.NAMES[k])
            widget.setStyleSheet("background:#2b465a;color:#e0edf8;padding:7px;border-radius:5px" if running else "background:#6a3d34;color:white;padding:7px;border-radius:5px" if failed else "background:#246b65;color:white;padding:7px;border-radius:5px" if done else "background:#e7edf3;color:#455d73;padding:7px;border-radius:5px")
        parts=["Objectives",*t.lesson["objectives"],"","Prerequisites",*(t.lesson["prerequisites"] or ["None specified"])]
        if self.embedded:
            parts.extend(["","Teaching targets",f"Slides: {t.brief['slides'] or 'Automatic'} · Minutes: {t.brief['minutes'] or 'Automatic'}"])
            prior=batch.book.knowledge(self.course.teams,t)
            if prior:
                parts.extend(["","Relevant earlier generated lectures",*[x["title"]+" · "+", ".join(x["taught"]) for x in prior]])
            if i:
                parts.extend(["","Previous planned lecture",self.course.teams[i-1].lesson["title"]])
        if self.flags.get(i+1):
            parts.extend(["","Review",*self.flags[i+1]])
        if "review" in t.results:
            parts.extend(["",t.results["review"]["summary"]])
        if "practice" in t.results:
            work=t.results["practice"]
            parts.extend(["",f'{len(work["questions"])} quiz questions   ·   {len(work["cards"])} flashcards'])
        if "slides" in t.results:
            slides=t.state.get("edited",t.results["slides"]["slides"])
            parts.extend(["","Slides",*[f'{j:02}   {s["title"]}' for j,s in enumerate(slides,1)]])
        parts.extend(["","Remaining requests",*[f"{a.NAMES[r]}   ·   {e.model}   ·   {price.dollars(e.amount)}" for n,r,e in self.estimates or [] if n==t.number and r not in t.results]])
        self.details.setPlainText("\n".join(parts))
        if self.embedded and self.agent_role:
            self.show_agent(self.agent_role)

    def show_overview(self):
        self.agent_role=None
        self.retry_btn.setEnabled(False)
        self.select(self.selected-1)

    def show_agent(self,role):
        self.agent_role=role
        team=self.course.teams[self.selected-1]
        result=team.results.get(role)
        error=team.state.get("failed_"+role)
        missing=[a.NAMES[r] for r in a.DEPS[role] if r not in team.results]
        stage="Running" if self.proc and self.task and self.task[0].number==team.number and self.task[1]["role"]==role else "Failed" if error else "Completed" if result is not None else "Pending"
        rows=[a.NAMES[role]+" · "+stage,team.lesson["title"],""]
        if missing:rows.append("Requires: "+", ".join(missing))
        if error:rows.extend(["Last error:",str(error.get("reason","Unknown error")),"Local repair could not validate this response. Review the saved output or approve a corrective request.",""])
        notice=team.repair_notice(role)
        if notice: rows.extend([notice,""])
        if result is not None:rows.extend(["Saved result",json.dumps(result,indent=2,ensure_ascii=False)])
        if not missing:
            try:rows.extend(["","Next call estimate: "+a.estimate(self.course.job(team,role,True)).describe()])
            except (ValueError,KeyError,TypeError) as exc:rows.append(str(exc))
        self.details.setPlainText("\n".join(rows))
        self.retry_btn.setEnabled(not self.proc and not missing)

    def run_agent(self):
        if not self.embedded or not self.agent_role or self.proc:return
        team=self.course.teams[self.selected-1];role=self.agent_role
        try:
            self.host.check_current()
            team,job=self.course.prepare_call(team,role,self.limit.value())
            estimate=a.estimate(job)
            d=enable_dialog_maximize(QDialog(self));d.setWindowTitle("Approve one agent request");d.resize(810,570)
            layout=QVBoxLayout(d)
            layout.addWidget(label(f"{a.NAMES[role]} · {estimate.describe()}","heading",True))
            layout.addWidget(label("Only this agent will run. Its cited text and context are shown below. A changed result may invalidate dependent stages or a saved canvas; prior state is archived. The production budget applies.","muted",True))
            preview=QPlainTextEdit(json.dumps(job["payload"],indent=2,ensure_ascii=False));preview.setReadOnly(True);layout.addWidget(preview,1)
            row=box(layout,horizontal=True);row.addWidget(button("Cancel",d.reject));row.addStretch();row.addWidget(button("Approve one call",d.accept,"main"))
            if not d.exec() or not self.host.ensure_key(a.provider(job["model"])):return
            self.host.check_current()
            team,confirmed=self.course.prepare_call(team,role,self.limit.value())
            if confirmed["consent"]!=job["consent"]:raise ValueError("Request changed. Review the request again.")
            from b2s_course import atomic
            import uuid
            atomic(team.folder/("retry-"+uuid.uuid4().hex+".json"),a.encode(team.state))
            job["retry"]=True
            self.course.reserve(team,job,self.limit.value())
            self.active_scope=(team.number,);self.single_stage=True;self.pause_requested=False;self.auto_retry=False
            self.status.setText("Running "+a.NAMES[role]+" for the selected lecture…")
            self.start(job,(team,job))
        except (ValueError,OSError,KeyError,TypeError) as exc:self.status.setText(str(exc))

    def inspect(self):
        from b2s_agent_gui import Studio
        Studio(self.host,self.course.plan,self.list.currentRow(),course_managed=self.embedded).exec()
        self.course=batch.Course(self.host.root,self.course.plan)
        self.refresh()

    def begin(self):
        if self.embedded:
            try:
                self.host.check_current()
            except (ValueError,OSError,KeyError) as exc:
                self.status.setText(str(exc))
                return
        self.refresh()
        if not self.estimates:
            return
        scope=self.scope_numbers()
        estimates=[e for _,_,e in self.estimates]
        if self.limit.value() and (any(e.amount is None for e in estimates) or self.course.spent+sum(e.amount for e in estimates)>self.limit.value()):
            self.status.setText("Estimate unknown or over your limit. Review models and budget.")
            return
        d=enable_dialog_maximize(QDialog(self))
        d.setWindowTitle("Approve course requests")
        d.resize(870,660)
        layout=QVBoxLayout(d)
        layout.addWidget(label(f"{len(estimates)} requests    ·    {price.total(estimates)} estimated","heading"))
        layout.addWidget(label("Listed providers receive cited text, figure descriptions, teaching instructions, relevant earlier outputs and neighboring lecture outlines and slide titles. Generated material may cross providers. Images stay local. Estimates can change with generated content.","muted",True))
        preview=QPlainTextEdit()
        preview.setReadOnly(True)
        members = self.course.teams if scope is None else [self.course.teams[n - 1] for n in scope]
        included = "\n".join(f"{t.number:03}  {t.lesson['title']}" for t in members)
        preview.setPlainText("Lectures in scope\n" + included + "\n\nPending requests\n" + "\n".join(f"{n:02} · {a.NAMES[r]} · {e.model} · {e.describe()}" for n,r,e in self.estimates))
        layout.addWidget(preview)
        repair=QCheckBox("Automatically retry an invalid response once with the same provider (extra API cost)")
        repair.setEnabled(self.limit.value()>0)
        repair.setToolTip("Set a positive production budget first. Local repair remains free and enabled. A corrective request is budgeted separately and may cost up to another call per failed stage.")
        layout.addWidget(repair)
        layout.addWidget(label("Formatting errors are repaired locally first. Optional corrective calls use the same cited context, are checked against your budget estimate, and stop after one failed retry. Actual charges may differ.", "muted",True))
        def show_context():
            preview.setPlainText(a.encode([dict(number=t.number,preview=self.course.job(t,r,True)) for t,r in self.course.pending(scope)]))
        row=box(layout,horizontal=True)
        row.addWidget(button("Preview request data",show_context))
        row.addStretch()
        row.addWidget(button("Cancel",d.reject))
        row.addWidget(button("Approve and run",d.accept,"main"))
        if not d.exec():
            return
        for key in dict.fromkeys(a.provider(e.model) for e in estimates):
            if not self.host.ensure_key(key):
                return
        self.active_scope=scope
        self.remember_session()
        self.auto_retry=repair.isChecked() and self.limit.value()>0
        self.single_stage=False
        self.pause_requested=False
        self.advance()

    def advance(self):
        try:
            if self.pause_requested:
                self.pause_requested=False
                self.active_scope=None
                self.remember_session()
                self.refresh()
                self.status.setText("Paused. Completed results are saved. Review and resume when ready.")
                return
            pending=self.course.next_call(self.limit.value(), self.active_scope)
            if not pending:
                self.active_scope=None
                self.remember_session()
                self.refresh()
                self.status.setText("Selected scope complete. Export available slides, or choose another lecture or chapter.")
                if self.embedded and hasattr(self.host,"workflow_notice"):
                    self.host.workflow_notice(5)
                return
            t,job=pending
            self.list.blockSignals(True)
            self.list.setCurrentRow(t.number-1)
            self.selected=t.number
            self.list.blockSignals(False)
            self.select(t.number-1)
            self.status.setText(f'Lecture {t.number}   ·   {a.NAMES[job["role"]]}   ·   {job["model"]}   ·   {price.dollars(self.course.spent)} project total')
            self.course.reserve(t,job,self.limit.value())
            self.start(job,(t,job))
        except (ValueError,KeyError,OSError) as exc:
            self.active_scope=None
            self.refresh()
            self.status.setText(str(exc))

    def start(self,data,task=None):
        self.task=task
        partial_export=not task and bool(data.get("intermediate"))
        export_total=(len(self.course.available(data.get("scope"))) if partial_export else len(self.course.teams))
        p=self.proc=QProcess(self)
        self.controls()
        if self.embedded and task:self.select(task[0].number-1)
        cloud_environment(p,self.host,a.provider(task[1]["model"]) if task else None)
        self.output=b""
        def read():
            self.output+=bytes(p.readAllStandardOutput())
            while b"\n" in self.output and not task:
                line,self.output=self.output.split(b"\n",1)
                try:
                    obj=json.loads(line)
                except ValueError:
                    continue
                if "completed" in obj:
                    self.status.setText(f'Exported {obj["completed"]} of {export_total} lectures')
                else:
                    self.output=line+b"\n"+self.output
                    break
        p.readyReadStandardOutput.connect(read)
        p.readyReadStandardError.connect(lambda:p.readAllStandardError())
        def finish(*args):
            if self.proc!=p:
                return
            read()
            self.proc=None
            p.deleteLater()
            try:
                reply=json.loads(self.output)
                if task:
                    try:
                        self.course.record(*task,reply)
                    except a.OutputValidationError:
                        team,job=task
                        if not (self.auto_retry and not self.pause_requested and not job.get("repair_retry")):
                            raise
                        if self.embedded:self.host.check_current()
                        retry=self.course.corrective_call(team,job,self.limit.value(),approved=True)
                        self.status.setText(f"Lecture {team.number} · {a.NAMES[job['role']]} · one approved corrective request")
                        self.start(retry,(team,retry))
                        return
                    if self.single_stage:
                        self.single_stage=False
                        self.active_scope=None
                        self.refresh()
                        self.status.setText("Selected agent completed. Review its result and remaining stages.")
                    else:
                        self.update_view()
                        self.advance()
                else:
                    if "error" in reply:
                        raise ValueError(reply["error"])
                    self.refresh()
                    if partial_export:
                        self.status.setText("Intermediate slides exported. Open the snapshot, then review and resume missing stages at any time.")
                    else:
                        self.status.setText("Exported slides, batch QA, knowledge index, study materials, Moodle XML and IMS course. Choose Produce videos for narration.")
                    if not partial_export and self.embedded and hasattr(self.host,"workflow_notice"):
                        self.host.workflow_notice(6)
            except (ValueError,OSError,KeyError,TypeError,IndexError) as exc:
                if task:
                    self.course.abandon(task[1])
                self.single_stage=False
                self.active_scope=None
                self.pause_requested=False
                if task:self.remember_session()
                self.refresh()
                self.status.setText("Paused · "+str(exc)[:240]+" · Completed work is saved.")
        p.finished.connect(finish)
        p.errorOccurred.connect(lambda code:finish() if code==QProcess.FailedToStart else None)
        p.start(sys.executable,["-m","b2s_agents" if task else "b2s_batch"])
        p.write(a.encode(data).encode())
        p.closeWriteChannel()

    def stop(self):
        if self.proc:
            p,self.proc=self.proc,None
            if self.task:
                self.course.abandon(self.task[1])
            self.single_stage=False
            p.kill()
            if p.waitForFinished(2000) or p.state()==QProcess.NotRunning:
                p.deleteLater()
            else:
                p.finished.connect(p.deleteLater)
            self.active_scope=None
            self.pause_requested=False
            self.remember_session()
            self.refresh()
            self.status.setText("Stopped. Resume from the first unfinished step. An in-flight request may be billed; its estimate remains reserved." if self.task
                                else "Local export stopped. Previously saved exports and checkpoints are preserved.")

    def reject(self):
        if not self.proc:
            super().reject()

    def release_intermediate(self):
        if self.proc or not self.course.available():
            return
        try:
            if self.embedded:self.host.check_current()
        except (ValueError,OSError,KeyError) as error:
            self.status.setText(str(error));return
        d=enable_dialog_maximize(QDialog(self))
        d.setWindowTitle("Export available slides")
        d.resize(760,540)
        layout=QVBoxLayout(d)
        layout.addWidget(label("Intermediate PowerPoint export","heading"))
        layout.addWidget(label("Export saved slide content now. Missing notes, visuals and review stages are marked; lectures with no saved slides are skipped. This is local and does not modify generation checkpoints.","muted",True))
        scope=QComboBox()
        scope.addItems(["All available lectures","Selected chapter","Selected lecture"])
        layout.addWidget(scope)
        summary=QPlainTextEdit();summary.setReadOnly(True);layout.addWidget(summary,1)
        row=box(layout,horizontal=True)
        row.addWidget(button("Cancel",d.reject));row.addStretch()
        export=button("Export PowerPoint",d.accept,"main");row.addWidget(export)
        def numbers():
            return None if scope.currentIndex()==0 else (self.selected,) if scope.currentIndex()==2 else tuple(self.chapter_numbers[self.selected])
        def describe():
            chosen=numbers()
            members=self.course.teams if chosen is None else [self.course.teams[n-1] for n in chosen]
            available={t.number for t in self.course.available(chosen)}
            lines=[f"{len(available)} of {len(members)} lectures available", ""]
            for t in members:
                missing=[r for r in a.ROLES if r not in t.results]
                if t.number not in available:
                    status="Skipped — no saved slides"
                else:
                    status=f"{len(t.state.get('edited', t.results['slides']['slides']))} slides · " + (
                        "all agents complete" if not missing else "pending " + ", ".join(a.NAMES[r] for r in missing))
                lines.append(f"{t.number:03}  {t.lesson['title']}\n     {status}")
            summary.setPlainText("\n".join(lines));export.setEnabled(bool(available))
        scope.currentIndexChanged.connect(describe)
        describe()
        if not d.exec() or not self.course.available(numbers()):return
        design=self.host.design()
        self.status.setText("Exporting available slides locally…")
        self.start(dict(root=str(self.host.root),source=self.host.data["source"],revision=self.course.plan["revision"],
                        snapshot=self.course.snapshot(),theme=design.theme,mode=design.mode,brand=design.brand,
                        logo=b64encode(design.logo).decode(),intermediate=True,scope=numbers()))

    def open_intermediate_folder(self):
        if self.intermediate_destination:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.intermediate_destination)))

    def release(self):
        if self.proc or self.course.pending():return
        if QMessageBox.question(self,"Approve course export",f"{sum(map(len,self.flags.values()))} review items. Export all lectures with one design, quizzes, flashcards and speaker notes?")!=QMessageBox.Yes:
            return
        design=self.host.design()
        self.status.setText("Exporting the reviewed course…")
        self.start(dict(root=str(self.host.root),source=self.host.data["source"],revision=self.course.plan["revision"],
                        snapshot=self.course.snapshot(),theme=design.theme,mode=design.mode,brand=design.brand,
                        logo=b64encode(design.logo).decode()))

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.destination)))

    def videos(self):
        from b2s_video import course_items,open_queue
        folder=self.destination
        items=course_items(folder,a.draft.load(folder/"course.json"))
        active=getattr(self.host,"video_queue",None)
        if active and active.proc:
            self.status.setText("Finish the current video queue before starting another.")
            return
        if active:
            active.close()
        if not self.embedded:
            self.accept()
        queue=open_queue(self.host,items,folder/"videos")
        queue.bundle_folder=folder
