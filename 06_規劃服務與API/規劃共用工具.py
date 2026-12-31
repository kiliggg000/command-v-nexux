"""Small shared helpers: numbers, weeks, time, hashing, atomic file writes."""

from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from datetime import datetime, timezone


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def clean_path_text(value) -> str:
    """Strip whitespace and accidental pasted quotes (straight or curly) around a path."""
    s = str(value or "").strip()
    quote_pairs = (('"', '"'), ("'", "'"), ("\u201c", "\u201d"), ("\u2018", "\u2019"))
    changed = True
    while changed and s:
        changed = False
        s = s.strip()
        for left, right in quote_pairs:
            if len(s) >= 2 and s.startswith(left) and s.endswith(right):
                s = s[1:-1].strip()
                changed = True
        if s[:1] in ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019"):
            s = s[1:].strip()
            changed = True
        if s[-1:] in ('"', "'", "\u201c", "\u201d", "\u2018", "\u2019"):
            s = s[:-1].strip()
            changed = True
    return s


def parse_number(value, allow_text_placeholders=True):
    """Parse a spreadsheet/CSV cell into float, or None when missing.

    - numbers pass through; strings may contain thousands separators and
      currency/percent signs, or a trailing unit word ("170 Cases").
    - "#DIV/0", "#N/A", "-", "" and other placeholders return None when
      allow_text_placeholders is True, otherwise raise ValueError.
    """
    if value is None:
        return None
    if isinstance(value, bool):
        raise ValueError("boolean is not a number")
    if isinstance(value, (int, float)):
        if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
            return None
        return float(value)
    text = str(value).strip()
    if not text:
        return None
    if text.startswith("#") or text in {"-", "--", "—", "n/a", "N/A", "NA", "nil"}:
        if allow_text_placeholders:
            return None
        raise ValueError("placeholder")
    cleaned = text.replace(",", "").replace("$", "").replace("%", "").strip()
    # "170 Cases", "11 Pallets", "27 CBM", "15500kg" -> leading number
    token = cleaned.split()[0] if cleaned.split() else ""
    try:
        return float(token)
    except ValueError:
        # fall back: strip trailing letters, e.g. "15500kg"
        i = 0
        while i < len(token) and (token[i].isdigit() or token[i] in ".+-eE"):
            i += 1
        if i:
            try:
                return float(token[:i])
            except ValueError:
                pass
        if allow_text_placeholders:
            return None
        raise


def split_number_unit(value):
    """Split a cell like '170 Cases' into (170.0, 'Cases'); ('-') -> (None, '')."""
    if value is None:
        return None, ""
    if isinstance(value, (int, float)):
        return float(value), ""
    text = str(value).strip()
    if not text or text.startswith("#") or text == "-":
        return None, ""
    number = parse_number(text)
    if number is None:
        return None, text
    rest = text.lstrip("$ \t")
    # remove the numeric prefix
    idx = 0
    while idx < len(rest) and (rest[idx].isdigit() or rest[idx] in ",.+-"):
        idx += 1
    unit = rest[idx:].strip().lstrip("$").strip()
    return number, unit


def parse_week(value):
    """Return an int week in 1..52 or None if invalid."""
    if value is None:
        return None
    if isinstance(value, float):
        if value != int(value):
            return None
        value = int(value)
    if isinstance(value, int):
        return value if 1 <= value <= 52 else None
    text = str(value).strip()
    if not text:
        return None
    try:
        f = float(text)
    except ValueError:
        return None
    if f != int(f):
        return None
    w = int(f)
    return w if 1 <= w <= 52 else None


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def atomic_write_bytes(path: str, data: bytes) -> None:
    directory = os.path.dirname(os.path.abspath(path))
    os.makedirs(directory, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tmp-", dir=directory)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def atomic_write_text(path: str, text: str) -> None:
    atomic_write_bytes(path, text.encode("utf-8"))


def read_json(path: str, default=None):
    try:
        with open(path, "r", encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        return default


def write_json(path: str, obj) -> None:
    atomic_write_text(path, json.dumps(obj, ensure_ascii=False, indent=1, sort_keys=True))


def to_float(value, default=0.0):
    try:
        if value is None or value == "":
            return default
        return float(value)
    except (TypeError, ValueError):
        return default


def to_int(value, default=0):
    try:
        if value is None or value == "":
            return default
        return int(float(value))
    except (TypeError, ValueError):
        return default


# ---------------------------------------------------------------- spreadsheet readers

import csv
import io
import re
import zipfile
import xml.etree.ElementTree as ET

NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
REL_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"


def _col_index(ref: str) -> int:
    letters = re.match(r"[A-Z]+", ref).group()
    idx = 0
    for ch in letters:
        idx = idx * 26 + (ord(ch) - 64)
    return idx - 1


def read_xlsx(path: str) -> list[tuple[str, list[list[str | None]]]]:
    """Return [(sheet_name, rows)] where rows are lists of cell strings/None."""
    with zipfile.ZipFile(path) as z:
        names = set(z.namelist())
        shared: list[str] = []
        if "xl/sharedStrings.xml" in names:
            root = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in root.findall(f"{NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{NS}t")))

        rels: dict[str, str] = {}
        if "xl/_rels/workbook.xml.rels" in names:
            root = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            for rel in root:
                rid = rel.get("Id")
                target = rel.get("Target", "")
                if rid:
                    target = target.lstrip("/")
                    if not target.startswith("xl/"):
                        target = "xl/" + target
                    rels[rid] = target

        wb = ET.fromstring(z.read("xl/workbook.xml"))
        sheets: list[tuple[str, str]] = []
        for sheet in wb.iter(f"{NS}sheet"):
            rid = sheet.get(f"{REL_NS}id")
            target = rels.get(rid, "")
            if target in names:
                sheets.append((sheet.get("name") or target, target))

        result = []
        for name, target in sheets:
            root = ET.fromstring(z.read(target))
            rows: list[list[str | None]] = []
            for row_el in root.iter(f"{NS}row"):
                cells: dict[int, str | None] = {}
                max_col = -1
                for c in row_el.findall(f"{NS}c"):
                    ref = c.get("r") or ""
                    if not ref:
                        continue
                    col = _col_index(ref)
                    t = c.get("t")
                    v = c.find(f"{NS}v")
                    if t == "inlineStr":
                        val = "".join(x.text or "" for x in c.iter(f"{NS}t"))
                    elif v is None:
                        val = None
                    elif t == "s":
                        try:
                            val = shared[int(v.text)]
                        except (ValueError, IndexError):
                            val = None
                    elif t == "b":
                        val = "TRUE" if v.text == "1" else "FALSE"
                    else:
                        val = v.text
                    cells[col] = val
                    max_col = max(max_col, col)
                if max_col < 0:
                    continue
                rows.append([cells.get(i) for i in range(max_col + 1)])
            # trim trailing empty rows
            while rows and all(c is None or str(c).strip() == "" for c in rows[-1]):
                rows.pop()
            result.append((name, rows))
        return result


# Frequent Chinese characters (simplified + traditional, incl. common retail/supply-chain vocabulary).
# Used only to choose between legacy encodings when a CSV is not valid UTF-8 and has no BOM.
_FREQUENT_CJK = set(
    "的一是不了在人有我他这這個们們中來来上大為为和國国地到以說说時时也要就出會会可你對对生能而子那得於于著着下自之年過过"
    "發发後后作里用道行所然家種种事成方多經经么麼去法學学如都同現现當当沒没動动面起看定天分還还進进好小部其些主樣样理心"
    "她本前開开但因只從从想實实日軍军者意無无與与長长把機机十民第公此已工使情明性知全三又關关點点正業业外將将兩两高間间"
    "由問问很最重並并物手應应戰战向頭头文體体政美相見见被利什二等產产或新己制身果加西斯月話话合回特代內内信表化老給给"
    "世位次度門门任常先海通教兒儿原東东聲声提立及比員员解水名真論论處处走義义各入幾几口認认條条平系氣气題题活爾尔更別别"
    "打女變变四神總总何電电數数安少報报才結结反受目太量再感建務务做接必場场件計计管期市直德資资命山金指克許许統统區区保至"
    "隊队形社便空決决治展馬马科司五基眼書书非則则聽听白卻却界達达光放強强即像難难且權权思王象完設设式色路記记南品住告類类"
    "求據据程北邊边死張张該该交規规萬万取拉格望覺觉術术領领共確确傳传師师觀观清今切院讓让識识候帶带導导爭争運运笑飛飞風风"
    "步改收根造言聯联持組组每濟济車车親亲極极林服快辦办議议往元英士證证近失轉转夫令準准布始怎呢存未遠远叫台單单影具羅罗字"
    "愛爱擊击流備备兵連连調调深商算質质團团集百需價价花黨党華华城石級级整府離离況况亞亚請请技際际約约示復复病息究線线似官"
    "火斷断精滿满支視视消越器容照須须九增研寫写稱称企八功嗎吗包片史委乎查輕轻容易早曾除農农找裝装廣广顯显吧阿李標标談谈吃"
    "圖图念六引歷历首醫医局突專专費费號号盡尽另周較较注語语僅仅考落青隨随選选列武紅红響响雖虽推勢势參参希古眾众構构房半節节"
    "土投某案黑維维革劃划敵敌致陳陈律足態态護护七興兴派孩驗验責责營营星夠够章音跟志底站嚴严巴例防族供效續续施留講讲型料終终"
    "答緊紧黃黄絕绝奇察母京段依批群項项故按河米圍围江織织害鬥斗雙双境客紀纪採采舉举殺杀攻父蘇苏密低朝友訴诉止細细願愿千值仍"
    "男錢钱破網网熱热助倒育屬属坐帝限船臉脸職职速刻樂乐否剛刚威毛狀状率甚獨独球般普怕彈弹校苦創创假久錯错承印晚蘭兰試试股拿"
    "腦脑預预誰谁益陽阳若哪微尼繼继送急血驚惊傷伤素藥药適适波夜省初喜衛卫源食險险待述陸陆習习置居勞劳財财環环排福納纳歡欢雷"
    "警獲获模充負负雲云停木游龍龙樹树疑層层冷洲沖冲射略范竟句室異异激漢汉村哈策演簡简卡罪判擔担州靜静退既衣您宗積积餘余痛檢"
    "检差富靈灵協协角占配征修皮揮挥勝胜降階阶審审沉堅坚善媽妈劉刘讀读啊超免壓压銀银買买皇養养伊懷怀執执副亂乱抗犯追幫帮宣佛"
    "歲岁航優优怪香著田鐵铁控稅税左右份穿藝艺背陣阵草腳脚概惡恶塊块頓顿敢守酒島岛托央戶户烈洋哥索胡款靠評评版寶宝座釋释景顧"
    "顾弟登貨货互付伯慢歐欧換换聞闻危忙核暗姐介壞坏討讨麗丽良序升監监臨临亮露永呼味野架域沙掉括艦舰魚鱼雜杂誤误灣湾吉減减編"
    "编楚肯測测敗败屋跑夢梦散溫温困劍剑漸渐封救貴贵槍枪缺樓楼縣县尚毫移娘朋畫画班智亦耳恩短掌恐遺遗固席松秘謝谢魯鲁遇康慮虑"
    "幸均銷销鐘钟詩诗藏趕赶劇剧票損损忽巨炮舊旧端探湖錄录葉叶春鄉乡附吸予禮礼港雨呀板庭婦妇歸归睛飯饭額额含順顺輸输搖摇招婚"
    "脫脱補补謂谓督毒油療疗旅澤泽材滅灭逐莫筆笔亡鮮鲜詞词聖圣擇择尋寻廠厂睡博勒煙烟授諾诺倫伦岸奧奥唐賣卖俄炸載载洛健堂旁宮宫"
    "喝借君禁陰阴園园謀谋避抓榮荣姑孫孙逃牙束跳頂顶玉鎮镇雪午練练迫爺爷篇肉嘴館馆遍凡礎础洞卷坦牛寧宁紙纸諸诸訓训私莊庄祖絲"
    "丝翻暴森塔默握戲戏隱隐熟骨訪访弱蒙歌店鬼軟软典欲夥伙遭盤盘爸擴扩蓋盖弄雄穩稳忘億亿刺擁拥徒姆楊杨齊齐賽赛趣曲刀床迎冰虛"
    "虚玩析窗醒妻透購购替塞努休虎揚扬途侵刑綠绿兄迅套貿贸畢毕唯谷輪轮庫库跡迹尤競竞街促延震棄弃甲偉伟麻川申緩缓潛潜閃闪售燈"
    "灯針针哲絡络抵朱埃抱鼓植純纯夏忍頁页傑杰築筑折鄭郑貝贝尊吳吴秀混臣雅振染盛怒舞圓圆搞狂措姓殘残秋培迷誠诚寬宽宇猛擺摆梅"
    "毀毁伸摩盟末乃悲拍丁趙赵硬麥麦蔣蒋操耶阻訂订彩抽贊赞魔紛纷沿喊違违妹浪匯汇幣币豐丰藍蓝殊獻献桌啦瓦萊莱援譯译奪夺汽燒烧"
    "距裁偏符勇觸触課课敬哭懂牆墙召罰罚俠侠廳厅拜巧側侧韓韩冒債债曼融慣惯享戴童猶犹乘掛挂獎奖紹绍厚縱纵障訊讯涉徹彻刊丈爆烏"
    "乌役描洗瑪玛患妙鏡镜唱煩烦簽签仙彼弗症仿傾倾牌陷鳥鸟轟轰咱菜閉闭奮奋慶庆撤淚泪茶疾緣缘播朗杜奶季丹狗尾儀仪偷奔珠蟲虫駐"
    "驻孔宜艾橋桥淡翼恨繁寒伴峰疊叠獅狮售貨货品項项編编號号碼码箱數数重量體积積單单價价總总額额稅税費费運运輸输倉仓庫库存週"
    "周預预測测銷销促促銷销類型型正常備备註注規规格格裝装產产地地供供應应商商名名類类別别部部門门分分类类品品牌牌採采購购訂订"
    "單单到到貨货日日期期船船期期港港口口碼码头头客客户户销销售售退退货货发发票票币币港港元元美人民民币"
)


def _score_text(text: str) -> float:
    if not text:
        return 0.0
    good = sum(1 for ch in text if ch.isascii() or ch in _FREQUENT_CJK)
    return good / float(len(text))


def read_csv(path: str) -> list[tuple[str, list[list[str | None]]]]:
    """Read a CSV file (UTF-8 / UTF-16 with BOM / GBK / Big5 / cp1252 fallback).

    Chinese CSVs exported from Excel are often GBK, Big5 or UTF-16; cp1252 decodes almost any byte
    sequence, so it must only be the last resort. Legacy encodings are scored by how many characters
    are frequent Chinese / ASCII, which separates a correct decode from a mojibake decode.
    """
    raw = open(path, "rb").read()
    text = None
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            text = raw.decode("utf-16")
        except UnicodeDecodeError:
            text = None
    if text is None:
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError:
            text = None
    if text is None:
        best = None
        for enc in ("gbk", "big5", "cp1252"):
            try:
                candidate = raw.decode(enc)
            except UnicodeDecodeError:
                continue
            score = _score_text(candidate)
            if best is None or score > best[0]:
                best = (score, candidate)
        text = best[1] if best is not None else raw.decode("utf-8", errors="replace")
    rows = [list(r) for r in csv.reader(io.StringIO(text))]
    while rows and all(c is None or str(c).strip() == "" for c in rows[-1]):
        rows.pop()
    name = path.replace("\\", "/").rsplit("/", 1)[-1]
    return [(name, rows)]


def read_workbook(path: str) -> list[tuple[str, list[list[str | None]]]]:
    lower = path.lower()
    if lower.endswith(".xlsx") or lower.endswith(".xlsm"):
        return read_xlsx(path)
    if lower.endswith(".csv") or lower.endswith(".tsv"):
        return read_csv(path)
    raise ValueError("unsupported file type (expected .csv or .xlsx)")
