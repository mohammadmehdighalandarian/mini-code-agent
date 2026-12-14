"""Admin question editor screen."""

from __future__ import annotations

import tkinter as tk
from tkinter import messagebox

from ..models.question import Question
from .base_screen import BaseScreen


class AdminEditorScreen(BaseScreen):
    """Add, edit, and delete persisted fraction questions."""

    def __init__(self, master, app):
        super().__init__(master, app)
        self.questions = self.app.repository.load_all()
        self._editing_id: str | None = None

        tk.Label(
            self,
            text="Admin Editor",
            font=("TkDefaultFont", 20, "bold"),
        ).pack(pady=(24, 8))

        main = tk.Frame(self)
        main.pack(fill="both", expand=True, padx=20, pady=10)

        # Left: question list.
        list_frame = tk.Frame(main)
        list_frame.pack(side="left", fill="both", expand=True, padx=(0, 12))

        tk.Label(list_frame, text="Questions").pack(anchor="w")
        list_scrollbar = tk.Scrollbar(list_frame)
        list_scrollbar.pack(side="right", fill="y")

        self.question_list = tk.Listbox(list_frame, yscrollcommand=list_scrollbar.set, width=38)
        self.question_list.pack(side="left", fill="both", expand=True)
        list_scrollbar.config(command=self.question_list.yview)
        self.question_list.bind("<<ListboxSelect>>", self._on_select)

        # Right: editor form.
        form = tk.Frame(main)
        form.pack(side="right", fill="both", expand=True)

        self.id_var = tk.StringVar()
        self.prompt_var = tk.StringVar()
        self.options_var = tk.StringVar()
        self.answer_var = tk.StringVar()

        self._add_field(form, "ID", self.id_var)
        self._add_field(form, "Prompt", self.prompt_var)

        tk.Label(form, text="Options (comma separated)").pack(anchor="w", pady=(8, 0))
        tk.Entry(form, textvariable=self.options_var, width=42).pack(fill="x", pady=2)

        tk.Label(form, text="Correct answer").pack(anchor="w", pady=(8, 0))
        tk.Entry(form, textvariable=self.answer_var, width=42).pack(fill="x", pady=2)

        buttons = tk.Frame(form)
        buttons.pack(fill="x", pady=14)

        tk.Button(buttons, text="New", width=10, command=self._new).pack(side="left", padx=4)
        tk.Button(buttons, text="Save", width=10, command=self._save).pack(side="left", padx=4)
        tk.Button(buttons, text="Delete", width=10, command=self._delete).pack(side="left", padx=4)
        tk.Button(buttons, text="Back", width=10, command=self._back).pack(side="left", padx=4)

        self._refresh_list()
        self._clear_form()

    def _add_field(self, parent, label_text, variable) -> None:
        tk.Label(parent, text=label_text).pack(anchor="w", pady=(8, 0))
        tk.Entry(parent, textvariable=variable, width=42).pack(fill="x", pady=2)

    def _refresh_list(self) -> None:
        self.question_list.delete(0, "end")
        for question in self.questions:
            self.question_list.insert("end", f"{question.id}: {question.prompt}")

    def _clear_form(self) -> None:
        self._editing_id = None
        self.id_var.set("")
        self.prompt_var.set("")
        self.options_var.set("")
        self.answer_var.set("")
        self.question_list.selection_clear(0, "end")

    def _on_select(self, _event=None) -> None:
        selection = self.question_list.curselection()
        if not selection:
            return
        question = self.questions[selection[0]]
        self._editing_id = question.id
        self.id_var.set(question.id)
        self.prompt_var.set(question.get_prompt())
        self.options_var.set(", ".join(question.get_options()))
        self.answer_var.set(question.answer)

    def _new(self) -> None:
        self._clear_form()

    def _save(self) -> None:
        question_id = self.id_var.get().strip()
        prompt = self.prompt_var.get().strip()
        options = [option.strip() for option in self.options_var.get().split(",") if option.strip()]
        answer = self.answer_var.get().strip()

        try:
            question = Question(id=question_id, prompt=prompt, options=options, answer=answer)
        except ValueError as exc:
            messagebox.showerror("Invalid question", str(exc))
            return

        updated_questions = list(self.questions)

        if self._editing_id is not None:
            if question_id != self._editing_id and any(
                existing.id == question_id for existing in updated_questions
            ):
                messagebox.showerror(
                    "Duplicate ID",
                    f"A question with id {question_id!r} already exists.",
                )
                return
            updated_questions = [
                question if existing.id == self._editing_id else existing
                for existing in updated_questions
            ]
        else:
            if any(existing.id == question_id for existing in updated_questions):
                messagebox.showerror(
                    "Duplicate ID",
                    f"A question with id {question_id!r} already exists.",
                )
                return
            updated_questions.append(question)

        try:
            self.app.admin.update_questions(updated_questions)
        except ValueError as exc:
            messagebox.showerror("Could not save questions", str(exc))
            return

        self.questions = updated_questions
        self._refresh_list()
        self._clear_form()

    def _delete(self) -> None:
        selection = self.question_list.curselection()
        if not selection:
            messagebox.showinfo("Delete question", "Select a question to delete.")
            return

        if len(self.questions) <= 1:
            messagebox.showerror("Delete question", "At least one question is required.")
            return

        question = self.questions[selection[0]]
        if not messagebox.askyesno(
            "Delete question",
            f"Delete question {question.id!r}?",
        ):
            return

        updated_questions = [existing for existing in self.questions if existing.id != question.id]
        try:
            self.app.admin.update_questions(updated_questions)
        except ValueError as exc:
            messagebox.showerror("Could not save questions", str(exc))
            return

        self.questions = updated_questions
        self._refresh_list()
        self._clear_form()

    def _back(self) -> None:
        self.app.show_screen("menu")
