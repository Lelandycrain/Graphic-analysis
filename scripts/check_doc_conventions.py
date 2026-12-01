# -*- coding: utf-8 -*-
"""校验《A股短线交易知识问答》是否符合第 0 章约定（§0.2 分层 / §0.3 命名 / §0.4 标记 / 结构）。

用法：
    py scripts/check_doc_conventions.py            # 全量校验，问题即非零退出
    py scripts/check_doc_conventions.py --verbose  # 打印每章统计

校验项：
    1) §0.2 章节分层：从「章节分层声明」表解析每章应含的层
       · 标「仅认知」的章 → 正文必须有「ⓘ 仅认知，不进模型」
       · 声明含 规则/因子 的章 → 至少 1 处因子层证据（```代码块 / 阈值表 / config / src/…py）
       · 表里给出的「因子层落点」模块 → 必须出现在该章正文 **且** 出现在附录E
    2) 正文引用的 `src/….py` 必须能在附录E 查到
    3) 附录D 修订记录：版本严格升序、无重复
    4) 全文档：代码围栏成对、表格列数与表头一致、附录 A→F 单调
"""
from __future__ import annotations

import io
import os
import re
import sys

# 允许从 scripts/ 目录执行：把仓库根加入 sys.path（供 `from src.config import CONFIG`）
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

DOC = "docs/A股短线交易知识问答.md"
VERBOSE = "--verbose" in sys.argv
try:                                   # Windows 控制台默认 GBK，统一转 UTF-8 输出
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

problems: list[str] = []
warnings: list[str] = []


def load():
    txt = io.open(DOC, encoding="utf-8").read()
    return txt, txt.split("\n")


def chapter_spans(L):
    """返回 [(章号, 标题行号(1-based), 结束行号)]，只取 '## N.' 形式。"""
    heads = [(i, ln) for i, ln in enumerate(L) if re.match(r"^## \d+\. ", ln)]
    out = []
    for k, (i, ln) in enumerate(heads):
        num = re.match(r"^## (\d+)\.", ln).group(1)
        end = heads[k + 1][0] if k + 1 < len(heads) else len(L)
        # 若后面是附录，则截到附录前
        for j in range(i + 1, end):
            if L[j].startswith("## 附录"):
                end = j
                break
        out.append((num, i, end))
    return out


def parse_declaration(L):
    """解析 §0.2 的「章节分层声明」表 → {章号: (层文本, 落点文本)}。"""
    start = next(i for i, ln in enumerate(L) if "章节分层声明" in ln)
    decl = {}
    for ln in L[start:start + 40]:
        m = re.match(r"^\|\s*(\d+)\s*\|([^|]*)\|([^|]*)\|", ln)
        if m:
            decl[m.group(1)] = (m.group(2).strip(), m.group(3).strip())
    return decl


def factor_evidence(body):
    fences = sum(1 for x in body if x.strip().startswith("```"))
    thresh = sum(1 for x in body if x.strip().startswith("|")
                 and any(w in x for w in ("阈值", "≥", "≤", ">", "<"))
                 and not re.match(r"^\|[\s:\-|]+\|$", x.strip()))
    refs = sum(1 for x in body if "config" in x or re.search(r"src/[\w/]+\.py", x))
    return fences, thresh, refs


def check_naming(L, problems):
    """§0.3：前缀表的示例名 + 同义名登记表的规范名/别名 → 去 src/ 查是否存在。"""
    import glob
    import os

    src = [(f, io.open(f, encoding="utf-8").read())
           for f in glob.glob("src/**/*.py", recursive=True)]
    if not src:
        problems.append("§0.3 校验失败：未找到 src/**/*.py")
        return

    txt = "\n".join(L)
    # 路径存在性只看「现行正文」（附录D 是历史记录，允许出现旧路径）
    cut = txt.find("## 附录D")
    txt_now = txt[:cut] if cut > 0 else txt

    # (a) L1 前缀表：每个前缀至少要有 1 个真实存在的 `prefix*` 字段
    pre = re.search(r"\*\*L1 前缀表\*\*.*?\n\n(\|.*?)\n\n", txt, re.S)
    checked = 0
    if pre:
        for row in pre.group(1).splitlines():
            m = re.match(r"\|\s*`([a-z]{2,4}_)(?:`\s*/\s*`([a-z]{2,4}_))?", row)
            if not m:
                continue
            p1 = m.group(1)
            hit = any(re.search(r'"%s[a-z0-9_]+"' % p1, s) for _, s in src)
            checked += 1
            if not hit and not ("设计态" in row or "纯文档标签" in row):
                problems.append("§0.3 前缀 `%s` 在 src 中没有任何 `%s*` 字段（且未标设计态）" % (p1, p1))
    if VERBOSE:
        print("  §0.3 前缀行核对：%d 行" % checked)

    # (b) 同义名登记表：规范名与别名都要能在 src 找到
    reg = re.search(r"\*\*④ 同义名登记表.*?\n\n(\|.*?)\n\n", txt, re.S)
    names = []
    if reg:
        for row in reg.group(1).splitlines():
            cells = [c.strip() for c in row.strip().strip("|").split("|")]
            if len(cells) < 3 or cells[0].startswith("概念") or set(cells[0]) <= {"-", ":"}:
                continue
            for cell in cells[1:3]:
                names += re.findall(r"`([a-zA-Z_][\w]*)`", cell)
    for n in sorted(set(names)):
        if not any(re.search(r"\b%s\b" % re.escape(n), s) for _, s in src):
            problems.append("§0.3 同义名表里的 `%s` 在 src 中找不到" % n)
    if VERBOSE:
        print("  §0.3 同义名核对：%d 个" % len(set(names)))

    # (c) 前缀表里给的 `src/…py` 路径必须存在（仅现行正文）
    for path in sorted(set(re.findall(r"`(src/[\w/]+\.py)`", txt_now))):
        if not os.path.exists(path):
            problems.append("§0.3 引用的代码文件不存在：%s" % path)


def check_other_docs(problems):
    """其他文档（README + docs/*.md）里不应再出现「板块阶段 S0~S5」（2.md 冻结豁免）。"""
    import glob

    pat = re.compile(r"(板块阶段|板块周期|板块)\s*(S[0-5])\b")
    for f in sorted(glob.glob("docs/*.md") + glob.glob("*.md")):
        if f.endswith("2.md") or f.endswith("A股短线交易知识问答.md"):
            continue
        if f.replace("\\", "/").endswith("docs/修订记录.md"):
            continue          # 历史记录：允许出现旧编号
        s = io.open(f, encoding="utf-8").read()
        for i, ln in enumerate(s.split("\n"), 1):
            if pat.search(ln):
                problems.append("%s:%d 仍用旧编号「板块 S*」（应为 PL*）：%s"
                                % (f.replace("\\", "/"), i, ln.strip()[:60]))


def check_thresholds(L, problems):
    """§0.4：① 关键章必须有「默认档」表注；② [实测校准] 必须带出处；③ ⑤ 登记表出处文件须存在。"""
    import os

    txt = "\n".join(L)
    # ① 关键章默认档声明
    for num in ("7", "9", "12", "13", "14"):
        i = next((k for k, ln in enumerate(L) if ln.startswith("## %s. " % num)), None)
        if i is None:
            continue
        nxt = next((k for k in range(i + 1, len(L)) if L[k].startswith("## ")), len(L))
        body = "\n".join(L[i:nxt])
        if "阈值标记" not in body and "[需回测校准]" not in body:
            problems.append("第 %s 章缺少「阈值默认档」表注（§0.4）" % num)

    # ② [实测校准] 必须带 .py / output/ 出处（0.4 定义行与附录D 豁免）
    d = txt.find("## 附录D")
    body_now = txt[:d] if d > 0 else txt
    for i, ln in enumerate(body_now.split("\n"), 1):
        if "[实测校准]" in ln and not re.search(r"\.py|output/|\.md", ln):
            # 豁免：0.4 标记定义表、⑤ 登记表、章节「阈值标记」表注
            if "含义 | 处理方式" in ln or ln.strip().startswith("| 参数 |"):
                continue
            if "| **[实测校准]** |" in ln or "阈值标记" in ln or ln.startswith("| ④"):
                continue
            problems.append("第 %d 行 [实测校准] 缺脚本/报告出处" % i)

    # ③ ⑤ 登记表的出处文件存在（只查 `output/...` 与 `xxx.py`）
    reg = re.search(r"\*\*⑤ 阈值登记表.*?\n\n(\|.*?)\n\n", txt, re.S)
    if not reg:
        problems.append("§0.4 未找到「⑤ 阈值登记表」")
        return
    files = set()
    for row in reg.group(1).splitlines():
        for m in re.findall(r"`([\w./]+\.(?:py|txt|csv|yaml))`", row):
            files.add(m)
    for f in sorted(files):
        if not (f.startswith("run_") or f.startswith("src/") or f.startswith("output/")
                or f.startswith("config") or f.startswith("docs/")):
            continue
        if os.path.exists(f):
            continue
        if os.path.exists(os.path.join("scripts", f)):    # v7.24：脚本已收进 scripts/
            continue
        if f.startswith("output/"):
            warnings.append("§0.4 登记表提到的报告尚未生成：%s（跑一次对应脚本即可）" % f)
        else:
            problems.append("§0.4 登记表出处文件不存在：%s" % f)


def check_config_registry(L, problems):
    """§0.5：⑥ 参数登记表的 config 路径必须存在；标量值要一致。"""
    import re as _re

    from src.config import CONFIG

    txt = "\n".join(L)
    reg = _re.search(r"\*\*⑥ 参数登记表.*?\n\n(\|.*?)\n\n", txt, _re.S)
    if not reg:
        problems.append("§0.5 未找到「⑥ 参数登记表」")
        return

    def get(path):
        cur = CONFIG
        for k in path.split("."):
            if not isinstance(cur, dict) or k not in cur:
                return None, False
            cur = cur[k]
        return cur, True

    n = 0
    for row in reg.group(1).splitlines():
        cells = [c.strip() for c in row.strip().strip("|").split("|")]
        if len(cells) < 3:
            continue
        paths = _re.findall(r"`([a-z_]+(?:\.[a-z_0-9]+)+)`", cells[0])
        if not paths:
            continue
        for path in paths:
            val, ok = get(path)
            n += 1
            if not ok:
                problems.append("§0.5 登记表路径在 config 中不存在：%s" % path)
                continue
            # 标量值比对：文档值里出现该数字才认为一致
            if isinstance(val, (int, float)) and not isinstance(val, bool):
                nums = _re.findall(r"-?\d+(?:\.\d+)?", cells[1])
                if nums and not any(abs(float(x) - float(val)) < 1e-9 for x in nums):
                    problems.append("§0.5 %s config=%.4g，但登记表写的是「%s」"
                                    % (path, val, cells[1][:40]))
    if VERBOSE:
        print("  §0.5 登记表核对：%d 条路径" % n)


def check_division(L, problems):
    """§0.1：文档份数 / 链接目标 / 原文文件 / 2.md 只读声明，全部与实际文件对账。"""
    import glob

    txt = "\n".join(L)
    i = txt.find("### 0.1")
    j = txt.find("### 0.2")
    if i < 0 or j < 0:
        problems.append("§0.1 未找到（或未与 0.2 相邻）")
        return
    sec = txt[i:j]

    # ① 专项份数
    m = re.search(r"\*\*(\d+) 篇《因素专项_\*》", sec) or re.search(r"\| 26 \|", sec)
    real = len(glob.glob("docs/因素专项_*.md"))
    if m and m.group(1):
        if int(m.group(1)) != real:
            problems.append("§0.1 声明专项 %s 篇，实际 %d 篇" % (m.group(1), real))
    elif real:
        pass

    # ② 表格内链接目标存在（相对 docs/ 或仓库根）
    for link in set(re.findall(r"\]\(([^)#]+?)\)", sec)):
        cand = [os.path.join("docs", link), link]
        if not any(os.path.exists(c) for c in cand):
            problems.append("§0.1 链接目标不存在：%s" % link)

    # ③ 过程记录（6 份）与工程文档（2 份）必须真实存在（docs/ 相对本文）
    for f in ("1.md", "回测报告_v1.md", "回测报告_v2_F1F8.md",
              "研究结果_v3_出场与因子.md", "节点交易模型.md",
              "一页结论_能做什么不能做什么.md",
              "复盘脚本说明.md", "文档维护流程.md"):
        if not any(os.path.exists(c) for c in (os.path.join("docs", f), f)):
            problems.append("§0.1 声明的文件不存在：docs/%s" % f)
    if not os.path.exists("scripts/legacy/README.md"):
        problems.append("§0.1 声明的文件不存在：scripts/legacy/README.md")

    # ④ 2.md 必须存在且写明只读
    if not os.path.exists("docs/2.md"):
        problems.append("§0.1 声称 2.md 只读，但 docs/2.md 不存在")
    if "2.md" in sec and "只读" not in sec:
        problems.append("§0.1 提到 2.md 但未标注只读")

    # ⑤ 官方依据：README + 原文套数/文件数
    if not os.path.exists("docs/官方依据/README.md"):
        problems.append("§0.1 声称官方依据已存档，但 docs/官方依据/README.md 不存在")
    files = glob.glob("docs/官方依据/原文/*")
    m = re.search(r"(\d+)\s*套原文\s*/\s*(\d+)\s*个文件", sec)
    if not files:
        problems.append("§0.1 声称有原文，但 docs/官方依据/原文/ 为空")
    elif m:
        want_files = int(m.group(2))
        if want_files != len(files):
            problems.append("§0.1 声明原文 %d 个文件，实际 %d 个" % (want_files, len(files)))
        # 套数 = 去掉 .txt/.docx/.pdf 后的不同主名
        stems = {re.sub(r"\.(txt|docx|pdf|doc)$", "", os.path.basename(f)) for f in files}
        if int(m.group(1)) != len(stems):
            problems.append("§0.1 声明原文 %s 套，实际 %d 套（按文件名去后缀统计）"
                            % (m.group(1), len(stems)))
    elif files:
        problems.append("§0.1 未写明原文「N 套 / M 个文件」，无法核对（实际 %d 个文件）" % len(files))

    if VERBOSE:
        print("  §0.1 专项=%d｜原文文件=%d｜链接=%d"
              % (real, len(files), len(set(re.findall(r"\]\(([^)#]+?)\)", sec)))))


def check_doc_refs(problems):
    """其他文档（README + docs/*.md，2.md 冻结豁免）里引用的代码路径必须存在。"""
    import glob

    pat_src = re.compile(r"`(src/[\w/]+\.py)`")
    pat_scr = re.compile(r"`(scripts/[\w/]+\.py)`")
    pat_root = re.compile(r"`((?:run_|download_|rebuild_|main)[\w]*\.py)`")
    pat_cfg = re.compile(r"`(config/[\w./]+\.(?:yaml|yml))`")

    # src / scripts 下所有模块的 basename，供裸 `xxx.py` 解析
    src_files = [f.replace("\\", "/") for f in glob.glob("src/**/*.py", recursive=True)]
    src_names = {os.path.basename(f) for f in src_files}
    # v7.24：可执行脚本已收进 scripts/（含 legacy/），裸名解析要一并覆盖
    scr_files = [f.replace("\\", "/") for f in glob.glob("scripts/**/*.py", recursive=True)]
    src_names |= {os.path.basename(f) for f in scr_files}

    for f in sorted(glob.glob("docs/*.md") + ["README.md"]):
        if f.endswith("2.md") or f.endswith("A股短线交易知识问答.md"):
            continue
        if f.replace("\\", "/").endswith("docs/修订记录.md"):
            continue          # 历史记录：允许出现已删除脚本名（可 git 追溯）
        s = io.open(f, encoding="utf-8").read()
        for i, ln in enumerate(s.split("\n"), 1):
            # 豁免：明确写「已删除/已归档」且给出 git 取回命令的历史条目
            if "git show" in ln or "已删" in ln:
                continue
            for path in pat_src.findall(ln) + pat_scr.findall(ln):
                if not os.path.exists(path):
                    problems.append("%s:%d 引用的代码不存在：%s" % (f.replace("\\", "/"), i, path))
            # 裸 `run_x.py` / `download_x.py`：根目录或 scripts/（v7.24 起脚本在 scripts/）
            for path in pat_root.findall(ln):
                if not (os.path.exists(path) or os.path.exists(os.path.join("scripts", path))):
                    problems.append("%s:%d 引用的代码不存在：%s（根目录与 scripts/ 都没有）"
                                    % (f.replace("\\", "/"), i, path))
            for path in pat_cfg.findall(ln):
                if not os.path.exists(path):
                    problems.append("%s:%d 引用的配置不存在：%s" % (f.replace("\\", "/"), i, path))
            # 裸 xxx.py（不带目录）：只要 src/ 或根目录有一个同名文件即视为有效
            for name in re.findall(r"`([\w]+\.py)`", ln):
                if os.path.exists(name) or name in src_names:
                    continue
                # 跳过明显是“示例/伪代码”的（如 test_ 或 变量名）
                if name.startswith(("test_", "your_", "xxx")):
                    continue
                problems.append("%s:%d 引用的模块找不到：%s" % (f.replace("\\", "/"), i, name))

    if VERBOSE:
        print("  其他文档引用核对：src 模块 %d 个" % len(src_files))


def main():
    txt, L = load()
    appx_i = next(i for i, ln in enumerate(L) if ln.startswith("## 附录E"))
    appx = "\n".join(L[appx_i:])

    # ---- 0) §0.1 文档体系 ----
    check_division(L, problems)

    # ---- 1) 章节分层 ----
    decl = parse_declaration(L)
    if not decl:
        problems.append("§0.2 未找到「章节分层声明」表")
    spans = {num: (s, e) for num, s, e in chapter_spans(L)}
    for num, (layers, anchor) in decl.items():
        if num == "0" or num not in spans:
            continue
        s, e = spans[num]
        lines_ = L[s:e]
        body = "\n".join(lines_)
        cog_only = "仅认知" in layers
        has_rule = ("规则" in layers) or ("因子" in layers)
        f, th, rf = factor_evidence(lines_)          # 传「行列表」，不是字符串
        total = f + th + rf
        if cog_only and "仅认知，不进模型" not in body:
            problems.append("第 %s 章声明「仅认知」但正文缺少「ⓘ 仅认知，不进模型」标注" % num)
        if cog_only and total >= 3:
            problems.append("第 %s 章声明「仅认知」但正文有 %d 处因子层证据（应移除或改用词声明）"
                            % (num, total))
        if has_rule and total == 0:
            problems.append("第 %s 章声明含规则/因子，但正文无任何因子层证据（代码块/阈值表/config/src 引用）"
                            % num)
        for mod in re.findall(r"src/[\w/]+\.py", anchor):
            if mod.split("/")[-1] not in body:
                problems.append("第 %s 章声明落点 %s，但正文未出现该模块名" % (num, mod))
            if mod.split("/")[-1] not in appx:
                problems.append("第 %s 章落点 %s 未在附录E 登记" % (num, mod))
        if VERBOSE:
            print("  第 %-2s 章 层=%-14s 代码块=%d 阈值行=%d 引用=%d" % (num, layers[:14], f, th, rf))

    # ---- 2) §0.3 命名 ----
    check_naming(L, problems)

    # ---- 2b) 其他文档的旧编号 ----
    check_other_docs(problems)

    # ---- 2b2) 其他文档引用的代码路径 ----
    check_doc_refs(problems)

    # ---- 2c) §0.4 阈值标记 ----
    check_thresholds(L, problems)

    # ---- 2d) §0.5 参数登记表 ----
    check_config_registry(L, problems)

    # ---- 3) 正文引用模块 ⊆ 附录E ----
    body_all = "\n".join(L[:appx_i])
    refs = sorted(set(re.findall(r"src/[\w/]+\.py", body_all)))
    for mod in refs:
        if mod.split("/")[-1] not in appx:
            problems.append("正文引用 %s，但附录E 未登记" % mod)

    # ---- 3) 修订记录（v6.76 起完整版在 docs/修订记录.md） ----
    rec_path = "docs/修订记录.md"
    rec_txt = (io.open(rec_path, encoding="utf-8").read() if os.path.exists(rec_path) else txt)
    vs = [tuple(int(x) for x in m.group(1).lstrip("v").split("."))
          for m in re.finditer(r"^\|\s*\*\*(v[\d.]+)\*\*", rec_txt, re.M)]
    if vs != sorted(vs):
        problems.append("修订记录版本非升序（%s）" % rec_path)
    if len(vs) != len(set(vs)):
        problems.append("修订记录存在重复版本号（%s）" % rec_path)
    if not vs:
        problems.append("修订记录为空：%s" % rec_path)

    # ---- 4) 结构 ----
    if txt.count("```") % 2:
        problems.append("代码围栏数量为奇数（%d）" % txt.count("```"))
    hdr, bad = None, []
    for i, ln in enumerate(L, 1):
        if ln.startswith("|"):
            n = len(re.findall(r"(?<!\\)\|", ln))
            if re.match(r"^\|[\s:\-|]+\|$", ln):
                continue
            if hdr is None:
                hdr = n
            elif n != hdr:
                bad.append(i)
        else:
            hdr = None
    if bad:
        problems.append("表格列数错位 %d 处（首处行 %s）" % (len(bad), bad[:3]))
    apps = [ln.split()[1] for ln in L if re.match(r"^## 附录[A-F]", ln)]
    if apps != sorted(apps):
        problems.append("附录顺序非 A→F：%s" % apps)

    # ---- 输出 ----
    print("引用模块：%d 个（正文）" % len(refs))
    print("修订记录：%d 条，末条 v%s" % (len(vs), ".".join(map(str, vs[-1])) if vs else "-"))
    if warnings:
        print("\n提示（不影响通过）：")
        for w in warnings:
            print("  !", w)
    if problems:
        print("\n发现 %d 个问题：" % len(problems))
        for p in problems:
            print("  ✗", p)
        sys.exit(1)
    print("\n✓ 第 0 章约定全部通过")


if __name__ == "__main__":
    main()
