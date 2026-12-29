"""自建队列与隔离配置，仅在本机桌面验证 Tk。"""
import tkinter as tk
from tkinter import ttk
from unittest import TestCase
from unittest.mock import patch

import test_experience as experience
from scribe import center, model, theme
from scribe.jobs import Job
from scribe.reader import Reader


def descendants(parent):
    for child in parent.winfo_children():
        yield child
        yield from descendants(child)


class Appearance(TestCase):
    setUp = experience.Desktop.setUp
    cleanup_root = experience.Desktop.cleanup_root
    stop = experience.Desktop.stop

    def control(self, caption):
        return next(x for x in descendants(self.app.page)
                    if "text" in x.keys() and x["text"] == caption)

    def test_theme_preserves_context(self):
        a = self.app
        a.input.insert("end", experience.URL)
        job = Job(1, experience.URL, self.folder, {}, stage="已完成",
                  title="自建文稿", body="一行正文。\n" * 120)
        a.add(job)
        a.select(job.uid)
        reader = Reader(self.root, job)
        reader.win.geometry("740x480+15000+15000")
        errors = []
        self.root.report_callback_exception = lambda *err: errors.append(err)
        self.root.update()
        reader.text.yview_moveto(.5)
        self.root.update()
        before = reader.text.index("@0,0")
        center.center(a)
        for mode in ("浅色", "深色"):
            self.control(mode).invoke()
            self.root.update()
            self.assertEqual(reader.text.index("@0,0"), before)
            self.assertEqual(reader.text["bg"], theme.colors.PAPER)
            self.assertEqual(reader.search["fg"], theme.colors.INK)
            self.assertEqual(a.input["bg"], theme.colors.FIELD)
            self.assertEqual(a.input.tag_cget("bad", "background"), theme.colors.BAD)
            self.assertEqual(a.appearance.style.lookup("Treeview", "background"), theme.colors.PAPER)
            self.assertEqual(theme.preferences()["theme"], mode)
        self.control("宽松").invoke()
        self.root.update()
        self.assertEqual(int(reader.text["spacing2"]), theme.SPACING["宽松"])
        reader.resize(1)
        self.assertEqual(theme.preferences()["size"], 13)
        a.back()
        self.assertEqual(a.selected(), job)
        self.assertEqual(a.input.get("1.0", "end-1c"), experience.URL)
        self.assertFalse(errors)
        reader.win.destroy()

    def test_system_and_legacy_preferences(self):
        a = self.app
        model.change(defaults={"device":"cpu"}, managed={"example":"record"},
                     ui={"theme":"bad", "spacing":[], "size":999, "remember":"0"})
        self.assertEqual(theme.preferences(), theme.DEFAULTS)
        with patch("scribe.theme.dark_mode", return_value=True):
            a.appearance.update(theme="跟随系统")
            self.assertTrue(a.appearance.dark)
        with patch("scribe.theme.dark_mode", return_value=False):
            a.appearance.watch()
            self.assertFalse(a.appearance.dark)
        self.assertEqual(model.defaults()["device"], "cpu")
        self.assertEqual(model.settings()["managed"], {"example":"record"})
        with patch("scribe.theme.change", side_effect=OSError):
            center.center(a)
            self.control("深色").invoke()
            self.assertEqual(a.appearance.prefs["theme"], "跟随系统")
            self.assertTrue(self.control("设置未保存，请检查配置目录权限。"))

    def test_one_page_and_settings_scope(self):
        a = self.app
        center.options(a)
        picks = [x for x in descendants(a.page) if isinstance(x, ttk.Combobox)]
        picks[0].current(1)
        picks[1].current(1)
        self.control("应用到本批").invoke()
        self.assertTrue(a.force.get())
        self.assertEqual(a.current_lang(), "zh")
        self.assertIn("获取音频", a.feedback["text"])
        center.center(a)
        a.input.insert("end", experience.URL)
        self.assertEqual(a.submit(), "break")
        self.assertFalse(a.jobs)
        self.control("提交后收起输入区").invoke()
        self.assertTrue(theme.preferences()["fold"])
        self.control("采集与转写").invoke()
        model.change(defaults={"storage":"custom"})
        self.control("保存默认设置").invoke()
        self.assertEqual(model.defaults()["storage"], "custom")
        self.control("模型与组件").invoke()
        self.root.update()
        self.control("来源与校验").invoke()
        self.assertTrue(self.control("←  模型与组件"))
        self.assertFalse(any(isinstance(x, tk.Toplevel) for x in descendants(self.root)))
        a.back()
        with patch.object(a, "add") as add:
            a.submit()
            self.assertTrue(add.call_args.args[0].force)
        self.assertFalse(a.force.get())
        self.assertFalse(a.card.winfo_manager())
        self.assertFalse(a.batch_custom)

    def test_whole_row_and_geometry(self):
        a = self.app
        self.root.geometry("765x610+15000+15000")
        self.root.deiconify()
        self.root.update()
        center.center(a)
        self.root.update()
        self.control("队列密度").event_generate("<Button-1>")
        self.root.update()
        self.assertEqual(theme.preferences()["density"], "紧凑")
        self.control("恢复本页默认值").invoke()
        self.assertEqual(theme.preferences()["density"], "舒适")
        a.back()
        job = Job(1, experience.URL, self.folder, {}, stage="已取消")
        a.add(job)
        a.select(job.uid)
        positions = []
        for stage in ("读取视频信息", "获取音频  17%", "转写音频  90%"):
            job.stage = stage
            a.draw(job)
            a.refresh()
            self.root.update()
            positions.append([(w.winfo_rootx(), w.winfo_rooty()) for w in (a.go, a.buttons["取消任务"])])
        self.assertEqual(positions[0], positions[1])
        self.assertEqual(positions[1], positions[2])
        bounds = a.tree.bbox(job.uid)
        self.assertTrue(bounds)
        self.assertLessEqual(bounds[0] + bounds[2], a.tree.winfo_width())
        for x in (6, a.tree.winfo_width() - 7):
            a.tree.selection_remove(job.uid)
            a.tree.event_generate("<ButtonPress-1>", x=x, y=bounds[1]+8)
            a.tree.event_generate("<ButtonRelease-1>", x=x, y=bounds[1]+8)
            self.assertIs(a.selected(), job)
        job.stage = "已取消"
