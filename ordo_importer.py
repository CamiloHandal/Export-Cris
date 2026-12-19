import base64
import json
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from playwright.sync_api import sync_playwright

from scraper import _launch_browser

ORDO_URL = "https://ordorealitas.com/"

ORDO_SKILLS = [
    "Acrobacia",
    "Adestramento",
    "Artes",
    "Atletismo",
    "Atualidades",
    "Ciências",
    "Crime",
    "Diplomacia",
    "Enganação",
    "Fortitude",
    "Furtividade",
    "Iniciativa",
    "Intimidação",
    "Intuição",
    "Investigação",
    "Luta",
    "Medicina",
    "Ocultismo",
    "Percepção",
    "Pilotagem",
    "Pontaria",
    "Profissão",
    "Reflexos",
    "Religião",
    "Sobrevivência",
    "Tecnologia",
    "Tática",
    "Vontade",
]

ELEMENT_MAP = {
    "MORTE": "Morte",
    "SANGUE": "Sangue",
    "ENERGIA": "Energia",
    "CONHECIMENTO": "Conhecimento",
    "MEDO": "Medo",
}

ROMAN_CAT = {
    "0": "0",
    "1": "I",
    "2": "II",
    "3": "III",
    "4": "IV",
    "I": "I",
    "II": "II",
    "III": "III",
    "IV": "IV",
}


def _strip_ui_words(text: str) -> str:
    if not text:
        return ""
    ui = {
        "remover",
        "editar",
        "excluir",
        "duplicar",
        "ver mais",
        "ver menos",
        "fechar",
        "cancelar",
        "salvar",
    }
    lines = [l.strip() for l in str(text).splitlines()]
    kept = [l for l in lines if l.lower() not in ui]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()


def _to_int(val: Any, default: int = 0) -> int:
    m = re.search(r"-?\d+", str(val or ""))
    return int(m.group(0)) if m else default


def _extract_attributes(stats: Dict[str, Any]) -> List[int]:
    # 1. Structured attributes if extracted
    attrs = stats.get("attributes", [])
    order = ["AGI", "FOR", "INT", "PRE", "VIG"]
    if attrs:
        by_key = {}
        for a in attrs:
            lbl = str(a.get("label", "")).upper()[:3]
            by_key[lbl] = _to_int(a.get("value"), 1)
        if any(k in by_key for k in order):
            return [by_key.get(k, 1) for k in order]

    # 2. Fallback: first 5 integer lines in stats.raw_text (CRIS pentagram DOM order: FOR, AGI, INT, VIG, PRE)
    raw = str(stats.get("raw_text", ""))
    nums: List[int] = []
    for line in raw.splitlines():
        s = line.strip()
        if re.fullmatch(r"-?\d+", s):
            nums.append(int(s))
            if len(nums) == 5:
                break
        elif nums:
            break
    if len(nums) == 5:
        # Map CRIS [FOR, AGI, INT, VIG, PRE] -> [AGI, FOR, INT, PRE, VIG]
        return [nums[1], nums[0], nums[2], nums[4], nums[3]]
    return [1, 1, 1, 1, 1]


def _extract_skills(cris_skills: List[Dict[str, Any]]) -> Dict[str, Dict[str, str]]:
    result: Dict[str, Dict[str, str]] = {name: {"g": "0", "b": "0"} for name in ORDO_SKILLS}
    norm_lookup = {name.lower(): name for name in ORDO_SKILLS}

    for row in cris_skills or []:
        if not isinstance(row, dict):
            continue
        if "name" in row:
            raw_name = str(row.get("name", ""))
            raw_train = str(row.get("training", "0"))
            raw_other = str(row.get("other", "0"))
        else:
            cells = list(row.get("cells", []))
            while len(cells) > 5 and not str(cells[0]).strip():
                cells.pop(0)
            if not cells:
                continue
            raw_name = str(cells[0]) if len(cells) > 0 else ""
            raw_train = str(cells[3]) if len(cells) > 3 else "0"
            raw_other = str(cells[4]) if len(cells) > 4 else "0"

        clean_name = re.sub(r"[*+]", "", raw_name).strip()
        target_key = norm_lookup.get(clean_name.lower())
        if not target_key:
            continue

        # Training level: 0, 5, 10, 15
        train_val = 0
        m = re.match(r"^\s*(\d+)", raw_train)
        if m:
            v = int(m.group(1))
            train_val = v if v in (0, 5, 10, 15) else 0
        else:
            tl = raw_train.lower()
            if "destreinado" in tl:
                train_val = 0
            elif "expert" in tl:
                train_val = 15
            elif "veterano" in tl:
                train_val = 10
            elif "treinado" in tl:
                train_val = 5

        other_val = _to_int(raw_other, 0)
        result[target_key] = {"g": str(train_val), "b": str(other_val)}

    return result


def _extract_proficiencies(stats: Dict[str, Any]) -> Dict[str, bool]:
    text = ""
    for item in stats.get("misc", []) + stats.get("vitals", []):
        if "PROFICI" in str(item.get("label", "")).upper():
            text += " " + str(item.get("value", ""))
    tl = text.lower()
    return {
        "simples": "simples" in tl,
        "taticas": ("tática" in tl) or ("tatica" in tl),
        "pesadas": "pesada" in tl and "prote" not in tl.split("pesada")[0][-15:],
        "protLeve": ("proteção leve" in tl) or ("proteções leves" in tl) or ("leve" in tl),
        "protPesada": ("proteção pesada" in tl) or ("proteções pesadas" in tl),
    }


def _extract_attacks(combat_tab: Dict[str, Any]) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    attacks: List[Dict[str, Any]] = []
    attack_habs: List[Dict[str, Any]] = []

    meta_line_re = re.compile(
        r"^(Dano|Cr[íi]tico|Ataque B[ôo]nus|Tipo de Dano|Dano Extra|Alcance|Per[íi]cia|Atributo Dano)\s*:",
        re.I,
    )
    dice_only_re = re.compile(r"^[\d\s+\-*/dDxX().,]+$")

    for card in combat_tab.get("cards", []):
        name = (card.get("title") or "").strip()
        body = _strip_ui_words(card.get("body") or "")
        if not name and not body:
            continue

        dano = ""
        dano_extra = ""
        tipo_dano = ""
        crit_raw = ""
        margem = 20
        mult = "x2"
        alcance = ""
        skill = ""
        atk_bonus = 0
        max_municao = 0

        m_mun = re.search(r"\(\s*\d+\s*/\s*(\d+)\s*Balas?\s*\)", name, re.I)
        if m_mun:
            max_municao = int(m_mun.group(1))

        m_dano = re.search(r"^Dano:\s*(.*)$", body, re.I | re.M)
        if m_dano:
            dano = m_dano.group(1).strip()

        m_dano_extra = re.search(r"^Dano Extra:\s*(.*)$", body, re.I | re.M)
        if m_dano_extra:
            dano_extra = m_dano_extra.group(1).strip()

        m_tipo = re.search(r"^Tipo de Dano:\s*(.*)$", body, re.I | re.M)
        if m_tipo:
            tipo_dano = m_tipo.group(1).strip()

        m_crit = re.search(r"^Cr[íi]tico:\s*(.*)$", body, re.I | re.M)
        if m_crit:
            crit_raw = m_crit.group(1).strip()
            m_mc = re.search(r"(\d+)\s*/\s*(x\d+)", crit_raw, re.I)
            if m_mc:
                margem = int(m_mc.group(1))
                mult = m_mc.group(2).lower()
            else:
                m_x = re.search(r"(x\d+)", crit_raw, re.I)
                if m_x:
                    mult = m_x.group(1).lower()
                m_m = re.search(r"\b(\d{2})\b", crit_raw)
                if m_m:
                    margem = int(m_m.group(1))

        m_bonus = re.search(r"^Ataque B[ôo]nus:\s*(-?\d+)", body, re.I | re.M)
        if m_bonus:
            atk_bonus = int(m_bonus.group(1))

        m_alc = re.search(r"^Alcance:\s*(.*)$", body, re.I | re.M)
        if m_alc:
            alc = m_alc.group(1).strip()
            if alc != "-":
                alcance = alc

        m_sk = re.search(r"^Per[íi]cia:\s*(.*)$", body, re.I | re.M)
        if m_sk:
            sk = m_sk.group(1).strip()
            if sk in ("Luta", "Pontaria", "Artes", "Ocultismo"):
                skill = sk

        # Detect any embedded text / special rules inside the attack card
        extra_lines: List[str] = []
        for line in body.splitlines():
            s = line.strip()
            if not s:
                continue
            if meta_line_re.match(s):
                continue
            # Ignore stray ammo counter numbers like "18 2" or "16 3"
            if re.fullmatch(r"\d+(\s+\d+)?", s):
                continue
            extra_lines.append(s)

        has_text_damage = bool(
            dano
            and dano.lower() not in ("nenhum", "-")
            and not dice_only_re.match(dano)
        )
        has_embedded_text = bool(extra_lines or has_text_damage)

        if has_embedded_text:
            summary_parts: List[str] = []
            if dano and dano.lower() not in ("nenhum", "-"):
                summary_parts.append(f"Dano: {dano}")
            if dano_extra:
                summary_parts.append(f"Dano Extra: {dano_extra}")
            if tipo_dano and tipo_dano != "-":
                summary_parts.append(f"Tipo: {tipo_dano}")
            if crit_raw and crit_raw != "-":
                summary_parts.append(f"Crítico: {crit_raw}")
            if alcance:
                summary_parts.append(f"Alcance: {alcance}")
            if skill:
                summary_parts.append(f"Perícia: {skill}")

            hab_blocks: List[str] = []
            if summary_parts:
                hab_blocks.append(" | ".join(summary_parts))
            if extra_lines:
                hab_blocks.append("\n\n".join(extra_lines))

            attack_habs.append(
                {
                    "n": f"[Ataque] {name or 'Ataque'}",
                    "d": "\n\n".join(hab_blocks).strip(),
                    "_collapsed": True,
                }
            )

        # Ordo Realitas mult select supports x2, x3, x4 (fallback x4 if x5)
        if mult not in ("x2", "x3", "x4"):
            mult = "x4" if mult.startswith("x") and _to_int(mult, 2) >= 4 else "x2"

        atk_dano_clean = "" if dano.lower() in ("nenhum", "-") or has_text_damage else dano

        attacks.append(
            {
                "n": name or "Ataque",
                "t": "",
                "d": atk_dano_clean,
                "c": alcance,
                "margem": margem,
                "mult": mult,
                "dadoTeste": "",
                "maxMunicao": max_municao,
                "skill": skill,
                "customAtkBonus": atk_bonus,
                "customDmgBonus": 0,
            }
        )
    return attacks, attack_habs


def _extract_abilities(hab_tab: Dict[str, Any]) -> List[Dict[str, Any]]:
    habs: List[Dict[str, Any]] = []
    for card in hab_tab.get("cards", []):
        name = (card.get("title") or "").strip()
        body = _strip_ui_words(card.get("body") or "")
        if not name and not body:
            continue
        habs.append({"n": name or "Habilidade", "d": body, "_collapsed": True})
    return habs


def _extract_rituals(rit_tab: Dict[str, Any]) -> List[Dict[str, Any]]:
    rits: List[Dict[str, Any]] = []
    circle_cost = {"1": "1", "2": "3", "3": "6", "4": "10"}
    for card in rit_tab.get("cards", []):
        name = (card.get("title") or "").strip()
        body = _strip_ui_words(card.get("body") or "")
        if not name and not body:
            continue

        el = ""
        circulo = "1"
        m_el = re.search(r"\b(MORTE|SANGUE|ENERGIA|CONHECIMENTO|MEDO)\s*([1-4])?\b", body, re.I)
        if m_el:
            el = ELEMENT_MAP.get(m_el.group(1).upper(), "")
            if m_el.group(2):
                circulo = m_el.group(2)

        rits.append(
            {
                "n": name or "Ritual",
                "el": el,
                "c": circulo,
                "pe": circle_cost.get(circulo, "1"),
                "d": body,
                "_collapsed": True,
            }
        )
    return rits


def _extract_inventory(inv_tab: Dict[str, Any]) -> List[Dict[str, Any]]:
    items: List[Dict[str, Any]] = []
    for card in inv_tab.get("cards", []):
        name = (card.get("title") or "").strip()
        body = _strip_ui_words(card.get("body") or "")
        if not name and not body:
            continue

        cat = "0"
        esp = 1

        m_cat = re.search(r"Categoria:\s*([0-4IV]+)", body, re.I)
        if m_cat:
            cat = ROMAN_CAT.get(m_cat.group(1).upper(), "0")

        m_esp = re.search(r"Espa[çc]os?:\s*(-?\d+)", body, re.I)
        if m_esp:
            esp = int(m_esp.group(1))

        # Clean metadata lines from description
        desc_lines = []
        for line in body.splitlines():
            s = line.strip()
            if re.match(r"^(Categoria|Espa[çc]os?):", s, re.I):
                continue
            desc_lines.append(s)
        desc = re.sub(r"\n{3,}", "\n\n", "\n".join(desc_lines)).strip()

        items.append(
            {
                "n": name or "Item",
                "d": desc,
                "cat": cat,
                "esp": esp,
                "mod": [],
            }
        )
    return items


def _extract_portrait(cris_json: Dict[str, Any], portrait_path: Optional[Path]) -> str:
    # Prefer local portrait embedded as base64 if <= 400KB (survives CRIS shutdown!)
    if portrait_path and portrait_path.exists():
        try:
            raw = portrait_path.read_bytes()
            if len(raw) <= 400 * 1024:
                ext = portrait_path.suffix.lower().lstrip(".")
                mime = "image/jpeg" if ext in ("jpg", "jpeg") else f"image/{ext or 'png'}"
                return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"
        except Exception:
            pass

    header = cris_json.get("header", {})
    url = header.get("portrait_url") or cris_json.get("card_img") or ""
    return url or "https://r2.fivemanage.com/M1Zu8xQyApb3ScwIdX16o/ordo-realitas-logo-viny.png"


def convert_cris_to_ordo(cris_json: Dict[str, Any], portrait_path: Optional[Path] = None) -> Dict[str, Any]:
    header = cris_json.get("header", {})
    stats = cris_json.get("stats", {})
    tabs = cris_json.get("tabs", {})
    raw_stats = str(stats.get("raw_text", ""))

    nome = (header.get("personagem") or cris_json.get("card_name") or "Agente").strip()
    origem = (header.get("origem") or "").strip()
    classe_raw = (header.get("classe") or cris_json.get("card_class") or "").strip()
    classe = classe_raw if classe_raw in ("Mundano", "Sobrevivente", "Combatente", "Especialista", "Ocultista") else ""

    # Parse vitals
    vitals = stats.get("vitals", [])
    nex = 5
    nivel = 1
    def_eq = ""
    def_ou = ""
    status_nums: List[int] = []
    resistencias: List[Dict[str, str]] = []

    for v in vitals:
        lbl = str(v.get("label", "")).strip().upper()
        val = str(v.get("value", "")).strip()
        if "NEX" in lbl:
            nex = min(99, max(0, _to_int(val, 5)))
        elif "NÍVEL" in lbl or "NIVEL" in lbl:
            nivel = min(20, max(1, _to_int(val, 1)))
        elif "EQUIP" in lbl:
            def_eq = str(_to_int(val, 0)) if val else ""
        elif "OUTROS" in lbl:
            def_ou = str(_to_int(val, 0)) if val else ""
        elif "RESIST" in lbl and val:
            resistencias.append({"n": val, "v": ""})
        elif lbl == "STATUS" and val:
            status_nums.append(_to_int(val, 0))

    # Detect Sobrevivendo ao Horror rules (NÍVEL + DETERMINAÇÃO/PD)
    has_nivel = "NÍVEL" in raw_stats.upper()
    has_pd = ("DETERMINAÇÃO" in raw_stats.upper()) or ("PD / TURNO" in raw_stats.upper())

    if has_nivel:
        m_niv = re.search(r"NÍVEL\s*\n\s*(\d+)", raw_stats, re.I)
        if m_niv:
            nivel = min(20, max(1, int(m_niv.group(1))))

    # In CRIS, unlabeled "Status" numeric inputs are typically [pvA, pvM, pdA/sanA, pdM/sanM, ...]
    # Note: if current == max (e.g. 203/203), scraper dedup may have collapsed them into a single entry
    pv_a = str(status_nums[0]) if len(status_nums) >= 1 else "10"
    pv_m = str(status_nums[1]) if len(status_nums) >= 2 and status_nums[1] > 0 else pv_a
    pd_a = str(status_nums[2]) if len(status_nums) >= 3 else "10"
    if len(status_nums) >= 4 and status_nums[3] >= status_nums[2] and status_nums[3] > 0:
        pd_m = str(status_nums[3])
    else:
        pd_m = pd_a

    # Description fields
    desc_tab = tabs.get("DESCRIÇÃO") or tabs.get("DESCRICAO") or {}
    note_parts: List[str] = []
    back_parts: List[str] = []
    aparencia = ""
    objetivo = ""

    jogador = (header.get("jogador") or "").strip()
    if jogador:
        note_parts.append(f"Jogador: {jogador}")
    if classe_raw and not classe:
        note_parts.append(f"Classe (C.R.I.S.): {classe_raw}")

    for f in desc_tab.get("fields", []):
        fl = str(f.get("label", "")).strip().lower()
        fv = str(f.get("value", "")).strip()
        if not fv:
            continue
        if "anota" in fl:
            note_parts.append(fv)
        elif "apar" in fl:
            aparencia = fv
        elif "objetivo" in fl:
            objetivo = fv
        elif "personalidade" in fl:
            back_parts.append(f"Personalidade:\n{fv}")
        elif "hist" in fl:
            back_parts.append(f"Histórico:\n{fv}")
        else:
            note_parts.append(f"{f.get('label', 'Info')}:\n{fv}")

    combat_tab = tabs.get("COMBATE") or {}
    hab_tab = tabs.get("HABILIDADES") or {}
    rit_tab = tabs.get("RITUAIS") or {}
    inv_tab = tabs.get("INVENTÁRIO") or tabs.get("INVENTARIO") or {}

    attacks, attack_habs = _extract_attacks(combat_tab)
    all_habs = _extract_abilities(hab_tab) + attack_habs

    return {
        "_attrsFixed": True,
        "_barraExtraEnabled": False,
        "_extraBarsCount": 0,
        "_extraLabel": "extra",
        "_extraLabel2": "extra",
        "_extraLabel3": "extra",
        "_extraLabel4": "extra",
        "_extraLabel5": "extra",
        "_lastNex": nex,
        "_lastNivel": nivel,
        "_modoSemSanidade": has_pd,
        "_modoSobrevivendoAoHorror": has_nivel,
        "_rodadasLoucura": [False, False, False],
        "_rodadasMorte": [False, False, False],
        "afinidade": "",
        "aparencia": aparencia,
        "attr": _extract_attributes(stats),
        "avt": _extract_portrait(cris_json, portrait_path),
        "back": "\n\n".join(back_parts).strip(),
        "classe": classe,
        "customPeBonus": 0,
        "customPvBonus": 0,
        "customSanBonus": 0,
        "dataCriacao": datetime.now().strftime("%d/%m/%Y"),
        "glowColor": "#7c3aed",
        "hab": all_habs,
        "nex": nex,
        "nivel": nivel,
        "nome": nome,
        "note": "\n\n".join(note_parts).strip(),
        "objetivo": objetivo,
        "origem": origem,
        "prestigio": 0,
        "proficiencias": _extract_proficiencies(stats),
        "profissao": "",
        "rit": _extract_rituals(rit_tab),
        "skills": _extract_skills(cris_json.get("skills", [])),
        "stats": {
            "defEq": def_eq,
            "defOu": def_ou,
            "extra2A": "0",
            "extra2M": "0",
            "extra3A": "0",
            "extra3M": "0",
            "extra4A": "0",
            "extra4M": "0",
            "extra5A": "0",
            "extra5M": "0",
            "extraA": "0",
            "extraM": "0",
            "pdA": pd_a,
            "pdM": pd_m,
            "peA": pd_a,
            "peM": pd_m,
            "pvA": pv_a,
            "pvM": pv_m,
            "sanA": pd_a,
            "sanM": pd_m,
        },
        "trilha": "",
        "inv": _extract_inventory(inv_tab),
        "atk": attacks,
        "res": resistencias,
        "_powerBonuses": {},
        "condicoesAtivas": [],
    }


def find_cris_json_files(backup_dir: Path) -> List[Path]:
    if not backup_dir.exists():
        return []
    return sorted(backup_dir.rglob("*_dados.json"))


def _find_portrait_near(json_path: Path) -> Optional[Path]:
    folder = json_path.parent
    for ext in ("png", "jpg", "jpeg", "webp"):
        candidate = folder / f"retrato.{ext}"
        if candidate.exists():
            return candidate
    return None


def run_import_to_ordo(
    backup_dir: Path,
    log: Callable[[str], None],
    on_progress: Callable[[int, int, str], None],
    stop_event: threading.Event,
    convert_only: bool = False,
) -> Dict[str, Any]:
    json_files = find_cris_json_files(backup_dir)
    if not json_files:
        return {
            "total": 0,
            "imported": 0,
            "converted": 0,
            "errors": [f"Nenhum arquivo '*_dados.json' encontrado em {backup_dir}"],
            "cancelled": False,
        }

    total = len(json_files)
    log(f"Encontrados {total} arquivos de fichas do C.R.I.S. em {backup_dir}")

    # Step 1: Convert all CRIS JSONs to Ordo Realitas JSON format
    converted_pairs: List[tuple[str, Path]] = []
    errors: List[str] = []

    for idx, src_path in enumerate(json_files):
        try:
            cris_data = json.loads(src_path.read_text(encoding="utf-8"))
            portrait = _find_portrait_near(src_path)
            ordo_data = convert_cris_to_ordo(cris_data, portrait_path=portrait)
            out_path = src_path.with_name(src_path.name.replace("_dados.json", "_ordorealitas.json"))
            out_path.write_text(json.dumps(ordo_data, ensure_ascii=False, indent=2), encoding="utf-8")
            converted_pairs.append((ordo_data.get("nome", src_path.stem), out_path))
            log(f"  ✓ Convertido: {ordo_data.get('nome', src_path.stem)} -> {out_path.name}")
        except Exception as e:
            err = f"Erro ao converter {src_path.name}: {e}"
            errors.append(err)
            log(f"  ✗ {err}")

    if convert_only or not converted_pairs:
        on_progress(total, total, f"Conversão concluída! {len(converted_pairs)}/{total} arquivos prontos.")
        return {
            "total": total,
            "imported": 0,
            "converted": len(converted_pairs),
            "errors": errors,
            "cancelled": False,
        }

    # Step 2: Open Ordo Realitas and import each converted JSON automatically via #fileImp
    imported = 0
    current_char_name = ["Agente"]

    with sync_playwright() as p:
        context = _launch_browser(p, log)
        try:
            page = context.pages[0] if context.pages else context.new_page()

            # Auto-accept alert/confirm dialogs and fill prompt() with the character name
            def _handle_dialog(dialog: Any) -> None:
                try:
                    if dialog.type == "prompt":
                        dialog.accept(current_char_name[0])
                    else:
                        dialog.accept()
                except Exception:
                    pass

            page.on("dialog", _handle_dialog)

            log("Abrindo o Ordo Realitas (https://ordorealitas.com/)...")
            page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)

            log("Aguardando você fazer login com Google no Ordo Realitas...")
            on_progress(0, len(converted_pairs), "Faça login no Ordo Realitas na janela do navegador...")

            # Wait for dashboard (#listArea or div.card.card-add) to become visible
            logged_in = False
            while not stop_event.is_set():
                try:
                    if page.locator("div.card.card-add").is_visible():
                        logged_in = True
                        break
                    if page.locator("#viewDashboard").is_visible() and page.locator("#listArea").is_visible():
                        logged_in = True
                        break
                except Exception:
                    pass
                time.sleep(0.8)

            if stop_event.is_set():
                log("Importação cancelada pelo usuário.")
                return {
                    "total": total,
                    "imported": imported,
                    "converted": len(converted_pairs),
                    "errors": errors,
                    "cancelled": True,
                }

            if not logged_in:
                return {
                    "total": total,
                    "imported": 0,
                    "converted": len(converted_pairs),
                    "errors": ["Login no Ordo Realitas não concluído."],
                    "cancelled": False,
                }

            page.wait_for_timeout(1000)

            for idx, (char_name, ordo_json_path) in enumerate(converted_pairs):
                if stop_event.is_set():
                    log("Importação interrompida pelo usuário.")
                    break

                try:
                    current_char_name[0] = char_name
                    on_progress(idx, len(converted_pairs), f"Importando ({idx + 1}/{len(converted_pairs)}): {char_name}...")
                    log(f"[{idx + 1}/{len(converted_pairs)}] Criando e importando: {char_name}")

                    # Ensure we're on dashboard
                    add_card = page.locator("div.card.card-add")
                    if not add_card.is_visible():
                        back_btn = page.locator("button[onclick='goHome()']")
                        if back_btn.count() > 0 and back_btn.first.is_visible():
                            back_btn.first.click()
                            page.wait_for_timeout(800)
                        else:
                            page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)
                    add_card.wait_for(state="visible", timeout=20000)

                    # Click "+ NOVA FICHA"
                    add_card.click()
                    page.wait_for_timeout(600)

                    # If a custom HTML modal asks for the new character's name before opening #viewFicha
                    if not page.locator("#viewFicha").is_visible():
                        filled = False
                        modal_inputs = page.locator(
                            ".modal input[type='text'], .modal input:not([type]), "
                            "[class*='modal'] input[type='text'], [class*='modal'] input:not([type]), "
                            "[id*='modal'] input[type='text'], [id*='modal'] input:not([type]), "
                            "[class*='overlay'] input[type='text'], [class*='overlay'] input:not([type]), "
                            "[id*='overlay'] input[type='text'], [id*='overlay'] input:not([type])"
                        )
                        for i in range(modal_inputs.count()):
                            inp = modal_inputs.nth(i)
                            if inp.is_visible():
                                inp.fill(char_name)
                                filled = True
                                page.wait_for_timeout(150)
                                confirm_btn = page.locator(
                                    ".modal button.btn-primary, [class*='modal'] button.btn-primary, "
                                    "[class*='overlay'] button.btn-primary, "
                                    "button:has-text('Criar'), button:has-text('CRIAR'), "
                                    "button:has-text('Confirmar'), button:has-text('CONFIRMAR'), "
                                    "button:has-text('OK')"
                                )
                                clicked_btn = False
                                for b_idx in range(confirm_btn.count()):
                                    btn = confirm_btn.nth(b_idx)
                                    if btn.is_visible():
                                        btn.click()
                                        clicked_btn = True
                                        break
                                if not clicked_btn:
                                    inp.press("Enter")
                                break

                        # Fallback: if an input is already focused inside a custom prompt overlay
                        if not filled:
                            try:
                                is_focused_input = page.evaluate(
                                    "() => document.activeElement && document.activeElement.tagName === 'INPUT'"
                                )
                                if is_focused_input:
                                    page.keyboard.type(char_name)
                                    page.keyboard.press("Enter")
                            except Exception:
                                pass

                    page.locator("#viewFicha").wait_for(state="visible", timeout=20000)
                    page.locator("#fileImp").wait_for(state="attached", timeout=15000)
                    page.wait_for_timeout(700)

                    # Upload converted Ordo Realitas JSON directly into #fileImp
                    page.locator("#fileImp").set_input_files(str(ordo_json_path))
                    page.wait_for_timeout(1800)

                    # Trigger an extra save check just to be 100% sure Firebase persisted it
                    try:
                        page.evaluate("() => { if (typeof saveImmediate === 'function') saveImmediate(); else if (typeof save === 'function') save(); }")
                    except Exception:
                        pass
                    page.wait_for_timeout(1000)

                    imported += 1
                    log(f"  ✓ Importado com sucesso no Ordo Realitas: {char_name}")

                    # Go back to dashboard for next sheet
                    back_btn = page.locator("button[onclick='goHome()']")
                    if back_btn.count() > 0 and back_btn.first.is_visible():
                        back_btn.first.click()
                        page.wait_for_timeout(800)
                    else:
                        page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)

                except Exception as e:
                    err = f"Erro ao importar {char_name}: {e}"
                    errors.append(err)
                    log(f"  ✗ {err}")
                    try:
                        page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        pass

            on_progress(
                len(converted_pairs),
                len(converted_pairs),
                f"Concluído! {imported}/{len(converted_pairs)} fichas importadas no Ordo Realitas.",
            )
            log(f"\nImportação finalizada! {imported} de {len(converted_pairs)} fichas importadas.")
            return {
                "total": total,
                "imported": imported,
                "converted": len(converted_pairs),
                "errors": errors,
                "cancelled": stop_event.is_set(),
            }
        finally:
            try:
                context.close()
            except Exception:
                pass


def fix_local_attributes(
    backup_dir: Path,
    log: Callable[[str], None],
    force: bool = False,
) -> Dict[str, int]:
    """Swap AGI<->FOR and PRE<->VIG on previously exported *_ordorealitas.json and C.R.I.S. Offline JSON files."""
    fixed_ordo = 0
    fixed_offline = 0
    skipped = 0

    if not backup_dir.exists():
        log(f"Pasta não encontrada: {backup_dir}")
        return {"fixed_ordo": 0, "fixed_offline": 0, "skipped": 0}

    # 1. Fix *_ordorealitas.json files
    for p in sorted(backup_dir.rglob("*_ordorealitas.json")):
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if data.get("_attrsFixed") and not force:
                skipped += 1
                continue
            attr = data.get("attr")
            if isinstance(attr, list) and len(attr) == 5:
                old_agi, old_for, old_int, old_pre, old_vig = attr
                data["attr"] = [old_for, old_agi, old_int, old_vig, old_pre]
                data["_attrsFixed"] = True
                p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                fixed_ordo += 1
                log(
                    f"  ✓ [Ordo JSON] {data.get('nome', p.name)}: "
                    f"AGI {old_agi}→{old_for}, FOR {old_for}→{old_agi}, PRE {old_pre}→{old_vig}, VIG {old_vig}→{old_pre}"
                )
        except Exception as e:
            log(f"  ✗ Erro em {p.name}: {e}")

    # 2. Fix _cris_offline/agents/*.json files
    offline_dir = backup_dir / "_cris_offline" / "agents"
    if offline_dir.exists():
        for p in sorted(offline_dir.glob("*.json")):
            try:
                data = json.loads(p.read_text(encoding="utf-8"))
                if data.get("_attrsFixed") and not force:
                    skipped += 1
                    continue
                attrs = data.get("attributes")
                if isinstance(attrs, dict) and all(k in attrs for k in ("AGI", "FOR", "PRE", "VIG")):
                    old_agi, old_for = attrs["AGI"], attrs["FOR"]
                    old_pre, old_vig = attrs["PRE"], attrs["VIG"]
                    attrs["AGI"], attrs["FOR"] = old_for, old_agi
                    attrs["PRE"], attrs["VIG"] = old_vig, old_pre
                    data["_attrsFixed"] = True
                    p.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
                    fixed_offline += 1
                    name = data.get("header", {}).get("personagem", p.stem)
                    log(
                        f"  ✓ [C.R.I.S. Offline] {name}: "
                        f"AGI {old_agi}→{old_for}, FOR {old_for}→{old_agi}, PRE {old_pre}→{old_vig}, VIG {old_vig}→{old_pre}"
                    )
            except Exception as e:
                log(f"  ✗ Erro em {p.name}: {e}")

    return {"fixed_ordo": fixed_ordo, "fixed_offline": fixed_offline, "skipped": skipped}


def run_fix_attributes_in_ordo(
    log: Callable[[str], None],
    on_progress: Callable[[int, int, str], None],
    stop_event: threading.Event,
) -> Dict[str, Any]:
    """Open ordorealitas.com, wait for login, and swap AGI<->FOR and PRE<->VIG on all sheets in the account."""
    fixed = 0
    errors: List[str] = []

    with sync_playwright() as p:
        context = _launch_browser(p, log)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.on("dialog", lambda d: d.accept())

            log("Abrindo o Ordo Realitas (https://ordorealitas.com/)...")
            page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)

            log("Aguardando você fazer login com Google no Ordo Realitas...")
            on_progress(0, 1, "Faça login no Ordo Realitas na janela do navegador...")

            logged_in = False
            while not stop_event.is_set():
                try:
                    if page.locator("div.card.card-add").is_visible() or (
                        page.locator("#viewDashboard").is_visible() and page.locator("#listArea").is_visible()
                    ):
                        logged_in = True
                        break
                except Exception:
                    pass
                time.sleep(0.8)

            if stop_event.is_set() or not logged_in:
                return {"total": 0, "fixed": 0, "errors": errors, "cancelled": stop_event.is_set()}

            page.wait_for_timeout(1200)
            cards = page.locator("#listArea a.card.card-link[data-ficha-id]")
            total = cards.count()
            log(f"Encontradas {total} ficha(s) no Ordo Realitas.")

            if total == 0:
                on_progress(1, 1, "Nenhuma ficha encontrada no Ordo Realitas.")
                return {"total": 0, "fixed": 0, "errors": errors, "cancelled": False}

            # Collect all ficha IDs first so navigation doesn't shift indices
            ficha_ids: List[str] = []
            for i in range(total):
                fid = cards.nth(i).get_attribute("data-ficha-id")
                if fid:
                    ficha_ids.append(fid)

            for idx, fid in enumerate(ficha_ids):
                if stop_event.is_set():
                    log("Correção interrompida pelo usuário.")
                    break

                try:
                    on_progress(idx, len(ficha_ids), f"Corrigindo ({idx + 1}/{len(ficha_ids)})...")
                    card_loc = page.locator(f"#listArea a.card.card-link[data-ficha-id='{fid}']")
                    if card_loc.count() > 0 and card_loc.first.is_visible():
                        card_loc.first.click()
                    else:
                        page.goto(f"{ORDO_URL}ficha/{fid}", wait_until="domcontentloaded", timeout=30000)

                    page.locator("#viewFicha").wait_for(state="visible", timeout=20000)
                    page.locator("#atr_agi").wait_for(state="visible", timeout=15000)
                    page.wait_for_timeout(600)

                    res = page.evaluate(
                        """() => {
                            const nome = document.getElementById('fNome')?.value || 'Ficha';
                            const agiEl = document.getElementById('atr_agi');
                            const forEl = document.getElementById('atr_for');
                            const preEl = document.getElementById('atr_pre');
                            const vigEl = document.getElementById('atr_vig');
                            if (!agiEl || !forEl || !preEl || !vigEl) return { ok: false, nome };

                            const oldAgi = agiEl.value;
                            const oldFor = forEl.value;
                            const oldPre = preEl.value;
                            const oldVig = vigEl.value;

                            agiEl.value = oldFor;
                            forEl.value = oldAgi;
                            preEl.value = oldVig;
                            vigEl.value = oldPre;

                            for (const el of [agiEl, forEl, preEl, vigEl]) {
                                el.dispatchEvent(new Event('input', { bubbles: true }));
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                            }
                            if (typeof calcAll === 'function') calcAll();
                            if (typeof save === 'function') save();
                            if (typeof saveImmediate === 'function') saveImmediate();

                            return { ok: true, nome, oldAgi, oldFor, oldPre, oldVig };
                        }"""
                    )
                    page.wait_for_timeout(1200)

                    if res and res.get("ok"):
                        fixed += 1
                        log(
                            f"  ✓ [{idx + 1}/{len(ficha_ids)}] {res['nome']}: "
                            f"AGI {res['oldAgi']}→{res['oldFor']}, FOR {res['oldFor']}→{res['oldAgi']}, "
                            f"PRE {res['oldPre']}→{res['oldVig']}, VIG {res['oldVig']}→{res['oldPre']}"
                        )
                    else:
                        errors.append(f"Campos de atributos não encontrados na ficha {fid}")

                    back_btn = page.locator("button[onclick='goHome()']")
                    if back_btn.count() > 0 and back_btn.first.is_visible():
                        back_btn.first.click()
                        page.locator("#listArea").wait_for(state="visible", timeout=15000)
                        page.wait_for_timeout(500)
                    else:
                        page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)
                        page.locator("#listArea").wait_for(state="visible", timeout=15000)

                except Exception as e:
                    err = f"Erro na ficha {fid}: {e}"
                    errors.append(err)
                    log(f"  ✗ {err}")
                    try:
                        page.goto(ORDO_URL, wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        pass

            on_progress(len(ficha_ids), len(ficha_ids), f"Concluído! {fixed}/{len(ficha_ids)} fichas corrigidas.")
            log(f"\nCorreção online finalizada! {fixed} de {len(ficha_ids)} fichas atualizadas no Ordo Realitas.")
            return {
                "total": len(ficha_ids),
                "fixed": fixed,
                "errors": errors,
                "cancelled": stop_event.is_set(),
            }
        finally:
            try:
                context.close()
            except Exception:
                pass
