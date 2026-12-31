import json
import re
import threading
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from playwright.sync_api import Locator, Page, sync_playwright

from ordo_importer import (
    _extract_abilities,
    _extract_attacks,
    _extract_attributes,
    _extract_inventory,
    _extract_proficiencies,
    _extract_rituals,
    _extract_skills,
    _find_portrait_near,
    _strip_ui_words,
    _to_int,
    find_cris_json_files,
)
from scraper import _launch_browser

FICHASOP_HOME_URL = "https://fichasop.com/fichas"
FICHASOP_CREATE_URL = "https://fichasop.com/fichas/criar?sistema=ordem-1&origem=zero"

# CRIS skill name -> FichasOP skill name (when different)
CRIS_TO_FICHASOP_SKILL = {
    "Ciências": "Ciência",
}

CAT_TO_NUM = {
    "0": "0",
    "I": "1",
    "II": "2",
    "III": "3",
    "IV": "4",
    "1": "1",
    "2": "2",
    "3": "3",
    "4": "4",
}

TRAIN_TO_GRAU = {
    "0": "0",
    "5": "1",
    "10": "2",
    "15": "3",
}

# Signature abilities -> Official Trilha name (NEX 40/65/99 weighted higher than NEX 10 to avoid Versatilidade confusion)
TRILHA_SIGNATURES = {
    # Ocultista
    "Conduíte": ["Ampliar Ritual", "Acelerar Ritual", "Anular Ritual", "Canalizar o Medo"],
    "Flagelador": ["Poder do Flagelo", "Abraçar a Dor", "Absorver Agonia", "Medo Tangível"],
    "Graduado": ["Saber Ampliado", "Grimório Ritualístico", "Rituais Eficientes", "Conhecendo o Medo"],
    "Intuitivo": ["Mente Sã", "Presença Poderosa", "Inabalável", "Presença do Medo"],
    "Lâmina Paranormal": ["Lâmina Maldita", "Gladiador Paranormal", "Conjuração Marcial", "Lâmina do Medo"],
    "Possuído": ["Poder não desejado", "As Sombras Dentro De Mim", "Ele Me Ensina", "Tornar-se um Só"],
    "Exorcista": ["Revelação do Mal", "Abençoar", "Cura pela Fé", "Expulsão"],
    "Parapsicólogo": ["Terapia", "Palavras-Chave", "Acalmar a Mente", "Reprogramação Mental"],
    # Combatente
    "Aniquilador": ["A Favorita", "Técnica Secreta", "Técnica Sublime", "Máquina de Matar"],
    "Comandante de Campo": ["Inspirar Confiança", "Estrategista", "Brecha na Guarda", "Oficial Comandante"],
    "Guerreiro": ["Técnica Letal", "Revidar", "Força Opressora", "Potência Máxima"],
    "Operações Especiais": ["Iniciativa Aprimorada", "Ataque Extra", "Surto de Adrenalina", "Sempre Alerta"],
    "Tropa de Choque": ["Casca Grossa", "Cai Dentro", "Duro de Matar", "Inquebrável"],
    "Agente Secreto": ["Carteirada", "O Sorriso", "Método Investigativo", "Multifacetado"],
    "Caçador": ["Rastrear o Paranormal", "Estudar a Presa", "Ponto Fraco", "Inimigo Mortal"],
    "Monstruoso": ["Ser Amaldiçoado", "Ser Macabro", "Ser Assustador", "Ser Aterrorizante"],
    # Especialista
    "Atirador de Elite": ["Mira de Elite", "Disparo Letal", "Disparo Impactante", "Atirar para Matar"],
    "Infiltrador": ["Ataque Furtivo", "Gatuno", "Assassinar", "Sombra Fugaz"],
    "Médico de Campo": ["Paramédico", "Equipe de Trauma", "Resgate", "Reanimação"],
    "Negociador": ["Eloquência", "Discurso Motivador", "Eu Conheço um Cara", "Truque de Mestre"],
    "Técnico": ["Inventário Otimizado", "Remendão", "Improvisar", "Preparado para Tudo"],
    "Bibliotecário": ["Leitura Dinâmica", "A Resposta Certa", "Enciclopédia"],
    "Muambeiro": ["Mascate", "Fabricação Própria", "Laboratório de Campo", "Mestre da Gambiarra"],
    "Perseverante": ["Soluções Improvisadas", "Fôlego Extra", "Determinação Inabalável", "Só Mais Uma Vez"],
}


def _infer_trilha(abilities: List[Dict[str, Any]]) -> str:
    """Infer official Trilha from NEX 10/40/65/99 ability titles, weighting NEX 40/65/99 higher than Versatilidade NEX 10."""
    scores: Dict[str, int] = {}
    for h in abilities or []:
        raw_title = (h.get("n") or "").strip()
        low_title = raw_title.lower()
        # Ignore abilities explicitly tagged as Versatilidade or custom source brackets
        if "[versatilidade]" in low_title:
            continue
        weight = 3 if re.search(r"NEX\s*(40|65|99)%", raw_title, re.I) else 1
        for trilha, sigs in TRILHA_SIGNATURES.items():
            for sig in sigs:
                if sig.lower() in low_title:
                    scores[trilha] = scores.get(trilha, 0) + weight
    if not scores:
        return ""
    return max(scores.items(), key=lambda kv: kv[1])[0]


def _parse_ritual_details(rit: Dict[str, Any]) -> Dict[str, str]:
    """Parse structured fields (circle, casting, range, target, duration, resistance, discente, verdadeiro, desc) from CRIS ritual body."""
    body = rit.get("d") or ""
    circle_num = str(rit.get("c") or "1").strip()
    circle_str = f"{circle_num}º círculo" if circle_num in ("1", "2", "3", "4") else "1º círculo"

    def _grab(pattern: str) -> str:
        m = re.search(pattern, body, re.I | re.M)
        return m.group(1).strip() if m else ""

    casting = _grab(r"^Execu[çc][ãa]o:\s*(.+)$")
    rng = _grab(r"^Alcance:\s*(.+)$")
    target = _grab(r"^(?:Alvo|[ÁA]rea|Efeito):\s*(.+)$")
    duration = _grab(r"^Dura[çc][ãa]o:\s*(.+)$")
    resistance = _grab(r"^Resist[êe]ncia:\s*(.+)$")

    disc_pe = ""
    disc_eff = ""
    m_disc = re.search(r"Discente\s*(?:\(\+(\d+)\s*P[ED]\))?\s*:\s*(.+?)(?=\n\s*Verdadeiro|\Z)", body, re.I | re.S)
    if m_disc:
        disc_pe = m_disc.group(1) or ""
        disc_eff = m_disc.group(2).strip()

    verd_pe = ""
    verd_eff = ""
    m_verd = re.search(r"Verdadeiro\s*(?:\(\+(\d+)\s*P[ED]\))?\s*:\s*(.+)\Z", body, re.I | re.S)
    if m_verd:
        verd_pe = m_verd.group(1) or ""
        verd_eff = m_verd.group(2).strip()

    return {
        "circle": circle_str,
        "casting": casting or "padrão",
        "range": rng or "pessoal",
        "target": target or "você",
        "duration": duration or "instantânea",
        "resistance": resistance,
        "discente_pe": disc_pe,
        "discente_effect": disc_eff,
        "verdadeiro_pe": verd_pe,
        "verdadeiro_effect": verd_eff,
        "effect": body or rit.get("n", "Ritual"),
    }


def _sanitize_fichasop_name(raw_name: str) -> str:
    """FichasOP only accepts letters and spaces (>= 2 letters) in #sheet-name."""
    cleaned = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ\s]", " ", raw_name or "")
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(re.sub(r"\s+", "", cleaned)) < 2:
        return "Agente Desconhecido"
    return cleaned[:80]


def _parse_cris_for_fichasop(cris_data: Dict[str, Any], portrait_path: Optional[Path]) -> Dict[str, Any]:
    header = cris_data.get("header", {})
    stats = cris_data.get("stats", {})
    tabs = cris_data.get("tabs", {})
    raw_stats = str(stats.get("raw_text", ""))

    raw_nome = (header.get("personagem") or cris_data.get("card_name") or "Agente").strip()
    nome = _sanitize_fichasop_name(raw_nome)
    jogador = (header.get("jogador") or "").strip()
    origem = (header.get("origem") or "").strip()
    classe_raw = (header.get("classe") or cris_data.get("card_class") or "").strip()
    classe = (
        classe_raw
        if classe_raw in ("Combatente", "Especialista", "Ocultista", "Mundano", "Sobrevivente")
        else "Combatente"
    )

    # _extract_attributes returns [AGI, FOR, INT, PRE, VIG] (fixed order)
    agi, forca, inte, pre, vig = _extract_attributes(stats)

    has_nivel = "NÍVEL" in raw_stats.upper()
    has_pd = ("DETERMINAÇÃO" in raw_stats.upper()) or ("PD / TURNO" in raw_stats.upper())

    nex = 5
    nivel = 1
    status_nums: List[int] = []
    for v in stats.get("vitals", []):
        lbl = str(v.get("label", "")).strip().upper()
        val = str(v.get("value", "")).strip()
        if "NEX" in lbl:
            nex = min(99, max(0, _to_int(val, 5)))
        elif "NÍVEL" in lbl or "NIVEL" in lbl:
            nivel = min(20, max(1, _to_int(val, 1)))
        elif lbl == "STATUS" and val:
            status_nums.append(_to_int(val, 0))

    if has_nivel:
        m_niv = re.search(r"NÍVEL\s*\n\s*(\d+)", raw_stats, re.I)
        if m_niv:
            nivel = min(20, max(1, int(m_niv.group(1))))

    pv_max = status_nums[1] if len(status_nums) >= 2 and status_nums[1] > 0 else (status_nums[0] if status_nums else 20)
    pd_a = status_nums[2] if len(status_nums) >= 3 else 10
    pd_max = status_nums[3] if len(status_nums) >= 4 and status_nums[3] >= pd_a and status_nums[3] > 0 else pd_a
    pe_max: Optional[int] = None
    if not has_pd and len(status_nums) >= 5:
        pe_a = status_nums[4]
        pe_max = status_nums[5] if len(status_nums) >= 6 and status_nums[5] >= pe_a and status_nums[5] > 0 else (pe_a if pe_a > 0 else None)

    # Skills
    skills_map = _extract_skills(cris_data.get("skills", []))

    # Combat attacks (keep full embedded details right on the weapon!)
    combat_tab = tabs.get("COMBATE") or {}
    attacks_parsed, _ = _extract_attacks(combat_tab)
    raw_combat_cards = combat_tab.get("cards", [])
    weapons: List[Dict[str, Any]] = []
    for idx, atk in enumerate(attacks_parsed):
        raw_body = _strip_ui_words(raw_combat_cards[idx].get("body", "")) if idx < len(raw_combat_cards) else ""
        m_dano_raw = re.search(r"^Dano:\s*(.*)$", raw_body, re.I | re.M)
        dano_str = atk.get("d") or (m_dano_raw.group(1).strip() if m_dano_raw else "")
        if dano_str.lower() in ("nenhum", "-"):
            dano_str = ""
        m_tipo = re.search(r"^Tipo de Dano:\s*(.*)$", raw_body, re.I | re.M)
        m_crit = re.search(r"^Cr[íi]tico:\s*(.*)$", raw_body, re.I | re.M)
        crit_raw = m_crit.group(1).strip() if m_crit else ""
        margem_val = atk.get("margem", 20)
        mult_val = atk.get("mult", "x2")
        if crit_raw:
            m_mc = re.search(r"(\d+)\s*/\s*(x\d+)", crit_raw, re.I)
            if m_mc:
                margem_val = int(m_mc.group(1))
                mult_val = m_mc.group(2).lower()
            else:
                m_x = re.search(r"(x\d+)", crit_raw, re.I)
                if m_x:
                    mult_val = m_x.group(1).lower()
                m_m = re.search(r"\b(\d{1,2})\b", crit_raw)
                if m_m:
                    margem_val = int(m_m.group(1))
        weapons.append(
            {
                "name": atk.get("n", "Ataque"),
                "damage": dano_str,
                "damage_type": m_tipo.group(1).strip() if m_tipo else "",
                "range": atk.get("c", ""),
                "crit_margin": str(margem_val),
                "crit_mult": mult_val,
                "attack_skill": atk.get("skill", "") or "Luta",
                "details": raw_body,
            }
        )

    abilities = _extract_abilities(tabs.get("HABILIDADES") or {})
    rituals = _extract_rituals(tabs.get("RITUAIS") or {})
    inventory = _extract_inventory(tabs.get("INVENTÁRIO") or tabs.get("INVENTARIO") or {})
    trilha = _infer_trilha(abilities)

    # Description fields
    desc_tab = tabs.get("DESCRIÇÃO") or tabs.get("DESCRICAO") or {}
    historia = ""
    aparencia = ""
    personalidade = ""
    anotacoes_parts: List[str] = []
    if raw_nome and raw_nome != nome:
        anotacoes_parts.append(f"Nome original (C.R.I.S.): {raw_nome}")
    if jogador:
        anotacoes_parts.append(f"Jogador: {jogador}")

    for f in desc_tab.get("fields", []):
        fl = str(f.get("label", "")).strip().lower()
        fv = str(f.get("value", "")).strip()
        if not fv:
            continue
        if "hist" in fl:
            historia = fv
        elif "apar" in fl:
            aparencia = fv
        elif "personalidade" in fl:
            personalidade = fv
        elif "objetivo" in fl:
            anotacoes_parts.append(f"Objetivo:\n{fv}")
        elif "anota" in fl:
            anotacoes_parts.append(fv)
        else:
            anotacoes_parts.append(f"{f.get('label', 'Info')}:\n{fv}")

    return {
        "nome": nome,
        "origem": origem,
        "classe": classe,
        "trilha": trilha,
        "nex": nex,
        "nivel": nivel,
        "has_nivel": has_nivel,
        "has_pd": has_pd,
        "attrs": {
            "agility": agi,
            "strength": forca,
            "intellect": inte,
            "presence": pre,
            "vigor": vig,
        },
        "pv_max": max(2, min(9999, pv_max)),
        "pd_max": max(2, min(999, pd_max)),
        "pe_max": max(1, min(999, pe_max)) if pe_max is not None else None,
        "proficiencias": _extract_proficiencies(stats),
        "skills": skills_map,
        "weapons": weapons,
        "abilities": abilities,
        "rituals": rituals,
        "inventory": inventory,
        "historia": historia,
        "aparencia": aparencia,
        "personalidade": personalidade,
        "anotacoes": "\n\n".join(anotacoes_parts).strip(),
        "portrait_path": portrait_path,
    }


def _set_switch(page: Page, label_text: str, target_on: bool) -> None:
    try:
        sw = page.get_by_role("switch", name=re.compile(re.escape(label_text), re.I)).first
        if sw.count() > 0 and sw.is_visible():
            checked = (sw.get_attribute("aria-checked") or "").lower() == "true"
            if checked != target_on:
                sw.click()
                page.wait_for_timeout(200)
    except Exception:
        pass


def _select_radix_picker(page: Page, trigger_selector: str, value: str, allow_custom: bool = True) -> None:
    if not value:
        return
    try:
        trigger = page.locator(trigger_selector).first
        if not trigger.is_visible():
            return
        trigger.click()
        dialog = page.locator("[role='dialog']").last
        dialog.wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(200)

        # Search inside dialog if search input exists
        search = dialog.locator("input[type='text'], input[type='search'], input:not([type])").first
        if search.count() > 0 and search.is_visible():
            search.fill(value)
            page.wait_for_timeout(250)

        # Try exact or case-insensitive option button match
        opt = dialog.get_by_role("button", name=re.compile(rf"^\s*{re.escape(value)}\s*$", re.I)).first
        if opt.count() > 0 and opt.is_visible():
            opt.click()
            page.wait_for_timeout(200)
            return

        # Try partial match inside dialog list
        partial = dialog.locator("button", has_text=re.compile(re.escape(value), re.I)).first
        if partial.count() > 0 and partial.is_visible():
            txt = (partial.inner_text() or "").lower()
            if "personalizar" not in txt and "fechar" not in txt and "cancelar" not in txt:
                partial.click()
                page.wait_for_timeout(200)
                return

        # Fallback: custom name via "Personalizar manualmente"
        if allow_custom:
            custom_btn = dialog.get_by_role("button", name=re.compile(r"Personalizar manualmente", re.I)).first
            if custom_btn.count() > 0 and custom_btn.is_visible():
                custom_btn.click()
                page.wait_for_timeout(200)
                custom_inp = dialog.locator("input[type='text'], input:not([type])").last
                if custom_inp.count() > 0 and custom_inp.is_visible():
                    custom_inp.fill(value)
                    confirm = dialog.get_by_role("button", name=re.compile(r"Confirmar|Usar|Salvar|Aplicar", re.I)).first
                    if confirm.count() > 0 and confirm.is_visible():
                        confirm.click()
                        page.wait_for_timeout(200)
                        return

        page.keyboard.press("Escape")
    except Exception:
        try:
            page.keyboard.press("Escape")
        except Exception:
            pass


def _fill_manual_vital(page: Page, input_selector: str, value: int) -> None:
    try:
        inp = page.locator(input_selector).first
        if inp.count() == 0:
            return
        inp.scroll_into_view_if_needed(timeout=3000)
        if not inp.is_visible():
            return

        # If input is readonly/disabled or text ("Ao criar"), toggle the nearest Auto switch off
        is_auto = (
            inp.is_disabled()
            or inp.get_attribute("readonly") is not None
            or (inp.get_attribute("type") == "text")
        )
        if is_auto:
            parent = inp.locator("xpath=ancestor::div[.//*[@role='switch']][1]")
            sw = parent.locator("[role='switch']").first
            if sw.count() > 0 and sw.is_visible():
                checked = (sw.get_attribute("aria-checked") or "").lower() == "true"
                if checked:
                    sw.click(timeout=3000)
                    page.wait_for_timeout(250)

        inp = page.locator(input_selector).first
        if inp.is_visible() and inp.is_editable():
            inp.fill(str(value), timeout=3000)
    except Exception:
        pass


def _set_attribute_value(page: Page, input_selector: str, attr_label: str, target_val: int) -> None:
    try:
        inp = page.locator(input_selector).first
        inp.scroll_into_view_if_needed(timeout=3000)
        inp.click(timeout=3000)
        inp.fill(str(target_val), timeout=3000)
        inp.press("Tab")
        page.wait_for_timeout(120)

        # Fallback: if React controlled input didn't accept fill(), step with +/- buttons
        cur_str = (inp.input_value() or "").strip()
        if cur_str != str(target_val):
            try:
                cur = int(cur_str)
            except ValueError:
                cur = 1
            diff = target_val - cur
            btn_prefix = "Aumentar" if diff > 0 else "Diminuir"
            btn = page.get_by_role("button", name=re.compile(rf"{btn_prefix}\s+{re.escape(attr_label)}", re.I)).first
            if btn.count() > 0 and btn.is_visible():
                for _ in range(min(abs(diff), 20)):
                    btn.click(timeout=1500)
                    page.wait_for_timeout(60)
    except Exception:
        pass


def _dismiss_initial_overlays(page: Page, max_rounds: int = 12) -> None:
    """Close onboarding tour (nextstep-overlay) and the post-creation progression wizard immediately via 'Fechar'."""
    try:
        page.evaluate("() => document.querySelectorAll('[data-name^=\"nextstep\"]').forEach(e => e.remove())")
    except Exception:
        pass

    close_first_re = re.compile(r"^\s*(Fechar|Fechar assistente|Sair|Dispensar|Pular tudo|Pular tour|Pular|×|✕)\s*$", re.I)
    confirm_close_re = re.compile(r"Fechar|Confirmar|Sair|Dispensar|Sim|Continuar|Pular", re.I)

    for _ in range(max_rounds):
        page.wait_for_timeout(350)
        dismissed_any = False

        # 1. Standalone floating tour button ("Pular")
        try:
            skip_btn = page.get_by_role("button", name=re.compile(r"^\s*(Pular|Pular tour|Pular tudo)\s*$", re.I)).first
            if skip_btn.count() > 0 and skip_btn.is_visible():
                skip_btn.click(timeout=2000)
                dismissed_any = True
                page.wait_for_timeout(300)
                continue
        except Exception:
            pass

        # 2. Any open dialog -> click "Fechar" first to exit the whole wizard at once
        try:
            dialogs = page.locator("[role='dialog']")
            if dialogs.count() > 0 and dialogs.last.is_visible():
                dlg = dialogs.last
                btn = dlg.get_by_role("button", name=close_first_re).first
                if btn.count() > 0 and btn.is_visible():
                    btn.click(timeout=2500)
                    dismissed_any = True
                    page.wait_for_timeout(350)
                    continue

                btn2 = dlg.get_by_role("button", name=confirm_close_re).first
                if btn2.count() > 0 and btn2.is_visible():
                    btn2.click(timeout=2500)
                    dismissed_any = True
                    page.wait_for_timeout(350)
                    continue

                page.keyboard.press("Escape")
                dismissed_any = True
                page.wait_for_timeout(300)
                continue
        except Exception:
            try:
                page.keyboard.press("Escape")
            except Exception:
                pass

        if not dismissed_any:
            break


def _clean_catalog_query(raw_name: str) -> str:
    s = (raw_name or "").strip()
    s = re.sub(r"^NEX\s*\d+%\s*[-–—:]\s*", "", s, flags=re.I)
    s = re.sub(r"\s*\[[^\]]+\]\s*", " ", s)
    s = re.sub(r"\s*\(\s*\d+(?:\s*/\s*\d+)?\s*Balas?\s*\)\s*", " ", s, flags=re.I)
    return re.sub(r"\s+", " ", s).strip()


def _try_add_from_library(page: Page, trigger_label: str, raw_name: str) -> bool:
    """Try adding an official ability/ritual/item/weapon from FichasOP's 'Escolher na biblioteca' (preserves automatic modifiers)."""
    query = _clean_catalog_query(raw_name)
    if len(query) < 2:
        return False

    try:
        add_btn = page.locator(f'button[aria-label="{trigger_label}"], button[title="{trigger_label}"]').first
        if add_btn.count() == 0:
            add_btn = page.get_by_role("button", name=re.compile(re.escape(trigger_label), re.I)).first
        if add_btn.count() == 0:
            return False

        add_btn.scroll_into_view_if_needed(timeout=3000)
        add_btn.click(timeout=4000)
        page.wait_for_timeout(300)

        lib_btn = page.get_by_role("button", name=re.compile(r"Escolher na biblioteca", re.I)).first
        if lib_btn.count() == 0 or not lib_btn.is_visible():
            _close_any_dialog(page)
            return False

        lib_btn.click(timeout=4000)
        dlg = page.locator("[role='dialog']").last
        dlg.wait_for(state="visible", timeout=5000)
        page.wait_for_timeout(450)

        search = dlg.locator("input[type='text'], input[type='search'], input:not([type])").first
        if search.count() == 0 or not search.is_visible():
            _close_any_dialog(page)
            return False

        search.fill(query, timeout=3000)
        page.wait_for_timeout(550)

        # Find exact first-line title match among visible result buttons
        target_norm = query.lower()
        result_btns = dlg.locator("button:not(:disabled)")
        matched_btn = None
        for i in range(min(result_btns.count(), 25)):
            b = result_btns.nth(i)
            try:
                if not b.is_visible():
                    continue
                first_line = ((b.inner_text() or "").splitlines()[0] if (b.inner_text() or "").splitlines() else "").strip().lower()
                if first_line == target_norm:
                    matched_btn = b
                    break
            except Exception:
                continue

        if matched_btn is None:
            _close_any_dialog(page)
            return False

        matched_btn.click(timeout=4000)
        page.wait_for_timeout(450)

        # Step 2: Click "Selecionar conteúdo" / "Selecionar ritual" / "Selecionar item" / "Selecionar arma"
        selected = False
        if page.locator("[role='dialog']").count() > 0 and page.locator("[role='dialog']").last.is_visible():
            cur_dlg = page.locator("[role='dialog']").last
            sel_btn = cur_dlg.get_by_role(
                "button",
                name=re.compile(r"Selecionar\s+\w+|Adicionar [àa] ficha|^\s*Adicionar\s*$|Usar", re.I),
            ).first
            if sel_btn.count() > 0 and sel_btn.is_visible() and not sel_btn.is_disabled():
                sel_btn.click(timeout=4000)
                selected = True
                page.wait_for_timeout(550)

        if not selected:
            _close_any_dialog(page)
            return False

        # Step 3: If "Selecionar ..." opened the pre-filled form modal, scroll to & click its final submit button
        if page.locator("[role='dialog']").count() > 0 and page.locator("[role='dialog']").last.is_visible():
            form_dlg = page.locator("[role='dialog']").last
            submit_btn = form_dlg.get_by_role(
                "button",
                name=re.compile(r"^\s*(Adicionar|Criar|Salvar|Confirmar)\s*$", re.I),
            ).first
            if submit_btn.count() > 0 and not submit_btn.is_disabled():
                submit_btn.scroll_into_view_if_needed(timeout=3000)
                submit_btn.click(timeout=5000)
                try:
                    form_dlg.wait_for(state="hidden", timeout=8000)
                except Exception:
                    pass
                page.wait_for_timeout(300)
            else:
                _close_any_dialog(page)
                return False

        _close_any_dialog(page)
        return True
    except Exception:
        _close_any_dialog(page)
        return False


def _close_any_dialog(page: Page) -> None:
    for _ in range(4):
        try:
            dialogs = page.locator("[role='dialog']")
            if dialogs.count() == 0 or not dialogs.last.is_visible():
                break
            dlg = dialogs.last
            close_btn = dlg.locator("button[aria-label*='Fechar' i], button[aria-label*='Close' i]").first
            if close_btn.count() > 0 and close_btn.is_visible():
                close_btn.click(timeout=1500)
            else:
                page.keyboard.press("Escape")
            page.wait_for_timeout(200)
        except Exception:
            break


def _import_single_character(page: Page, char: Dict[str, Any], log: Callable[[str], None]) -> None:
    # 1. Open creation wizard directly at Ordem 1 / Criar do zero
    page.goto(FICHASOP_CREATE_URL, wait_until="domcontentloaded", timeout=30000)
    page.locator("#sheet-name").wait_for(state="visible", timeout=20000)
    page.wait_for_timeout(300)

    # --- Etapa 1: Identidade ---
    page.locator("#sheet-name").fill(char["nome"])

    portrait_path: Optional[Path] = char.get("portrait_path")
    if portrait_path and portrait_path.exists():
        try:
            page.locator("#sheet-photo-preset").select_option("9")
            page.wait_for_timeout(350)
            file_inp = page.locator("input[type='file']").first
            file_inp.wait_for(state="attached", timeout=5000)
            file_inp.set_input_files(str(portrait_path))
            page.wait_for_timeout(800)

            # Confirm image cropper modal ("Recortar e enviar" or "Usar original")
            confirm_btn = page.get_by_role("button", name=re.compile(r"Recortar e enviar|Usar original", re.I)).first
            if confirm_btn.count() > 0 and confirm_btn.is_visible():
                confirm_btn.click(timeout=5000)
                page.wait_for_timeout(1000)
        except Exception as e:
            log(f"    Aviso: foto não enviada ({e})")
            _close_any_dialog(page)

    page.get_by_role("button", name=re.compile(r"Continuar para Conceito", re.I)).click()
    page.locator("#sheet-level").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(300)

    # --- Etapa 2: Conceito ---
    if char["has_nivel"]:
        _set_switch(page, "NEX & Experiência", True)
        try:
            exp_inp = page.locator("#sheet-experience-level")
            if exp_inp.is_visible():
                exp_inp.fill(str(char["nivel"]))
        except Exception:
            pass

    if char["has_pd"]:
        _set_switch(page, "Jogando sem Sanidade", True)

    page.locator("#sheet-level").fill(str(char["nex"]))

    if char["origem"]:
        _select_radix_picker(page, "#sheet-origin", char["origem"], allow_custom=True)
    if char["classe"]:
        _select_radix_picker(page, "#sheet-class", char["classe"], allow_custom=False)
    if char.get("trilha"):
        _select_radix_picker(page, "#sheet-path", char["trilha"], allow_custom=True)

    prof = char["proficiencias"]
    prof_labels = [
        ("Armas Simples", prof.get("simples", False)),
        ("Armas Táticas", prof.get("taticas", False)),
        ("Armas Pesadas", prof.get("pesadas", False)),
        ("Proteções Leves", prof.get("protLeve", False)),
        ("Proteções Pesadas", prof.get("protPesada", False)),
    ]
    for label, should_check in prof_labels:
        try:
            cb = page.get_by_role("checkbox", name=re.compile(re.escape(label), re.I)).first
            if cb.count() > 0 and cb.is_visible():
                if cb.is_checked() != should_check:
                    cb.click()
        except Exception:
            pass

    page.get_by_role("button", name=re.compile(r"Continuar para Atributos", re.I)).click()
    page.locator("#sheet-attr-strength").wait_for(state="visible", timeout=15000)
    page.wait_for_timeout(300)

    # --- Etapa 3: Atributos e recursos ---
    attrs = char["attrs"]
    _set_attribute_value(page, "#sheet-attr-strength", "Força", attrs["strength"])
    _set_attribute_value(page, "#sheet-attr-agility", "Agilidade", attrs["agility"])
    _set_attribute_value(page, "#sheet-attr-intellect", "Intelecto", attrs["intellect"])
    _set_attribute_value(page, "#sheet-attr-presence", "Presença", attrs["presence"])
    _set_attribute_value(page, "#sheet-attr-vigor", "Vigor", attrs["vigor"])

    _fill_manual_vital(page, "#sheet-vital-hp", char["pv_max"])
    if char["has_pd"]:
        _fill_manual_vital(page, "#sheet-vital-pd", char["pd_max"])
    else:
        _fill_manual_vital(page, "#sheet-vital-sanity", char["pd_max"])
        if char.get("pe_max") is not None:
            _fill_manual_vital(page, "#sheet-vital-energy", char["pe_max"])

    submit_btn = page.locator("button[type='submit']").filter(has_text=re.compile(r"Criar personagem", re.I)).first
    submit_btn.scroll_into_view_if_needed(timeout=5000)
    submit_btn.click(timeout=10000)
    page.wait_for_url(re.compile(r"/fichas/[0-9a-f]{8}-[0-9a-f]{4}-", re.I), timeout=30000)
    page.wait_for_timeout(1200)

    _dismiss_initial_overlays(page)

    # --- Sheet Editor: Perícias ---
    trained_skills = [
        (sk, vals)
        for sk, vals in char["skills"].items()
        if str(vals.get("g", "0")) != "0" or str(vals.get("b", "0")) != "0"
    ]
    if trained_skills:
        log(f"    Preenchendo {len(trained_skills)} perícias...")
        try:
            show_all = page.get_by_role("button", name=re.compile(r"Mostrar todas", re.I)).first
            if show_all.count() > 0 and show_all.is_visible():
                show_all.click()
                page.wait_for_timeout(300)
        except Exception:
            pass

        for sk_name, vals in trained_skills:
            fop_name = CRIS_TO_FICHASOP_SKILL.get(sk_name, sk_name)
            try:
                edit_btn = page.get_by_role("button", name=re.compile(rf"^Editar\s+{re.escape(fop_name)}$", re.I)).first
                if edit_btn.count() == 0:
                    continue
                edit_btn.scroll_into_view_if_needed(timeout=3000)
                edit_btn.click(timeout=4000)
                dialog = page.locator("[role='dialog']").last
                dialog.wait_for(state="visible", timeout=5000)

                grau = TRAIN_TO_GRAU.get(str(vals.get("g", "0")), "0")
                train_sel = dialog.get_by_label(re.compile(r"Grau de treinamento", re.I)).first
                if train_sel.count() > 0:
                    train_sel.select_option(grau, timeout=3000)

                bonus_val = str(vals.get("b", "0"))
                if bonus_val != "0":
                    bonus_inp = dialog.get_by_label(re.compile(r"B[ôo]nus adicional", re.I)).first
                    if bonus_inp.count() > 0:
                        bonus_inp.fill(bonus_val, timeout=3000)

                save_sk = dialog.get_by_role("button", name=re.compile(r"^\s*Salvar\s*$", re.I)).first
                save_sk.scroll_into_view_if_needed(timeout=3000)
                save_sk.click(timeout=4000)
                dialog.wait_for(state="hidden", timeout=6000)
                page.wait_for_timeout(150)
            except Exception:
                _close_any_dialog(page)

    # --- Sheet Editor: Armas / Combate ---
    _dismiss_initial_overlays(page, max_rounds=4)
    if char["weapons"]:
        log(f"    Adicionando {len(char['weapons'])} ataque(s)...")
        try:
            armas_tab = page.get_by_role("tab", name=re.compile(r"Armas", re.I)).first
            if armas_tab.count() > 0 and armas_tab.is_visible():
                armas_tab.click()
                page.wait_for_timeout(200)
        except Exception:
            pass

        for w in char["weapons"]:
            try:
                if _try_add_from_library(page, "Adicionar Arma", w["name"]):
                    continue
                add_btn = page.get_by_role("button", name=re.compile(r"Adicionar Arma", re.I)).first
                add_btn.scroll_into_view_if_needed(timeout=3000)
                add_btn.click(timeout=4000)
                page.wait_for_timeout(250)
                criar_btn = page.get_by_role("button", name=re.compile(r"Criar arma", re.I)).first
                if criar_btn.count() > 0 and criar_btn.is_visible():
                    criar_btn.click(timeout=4000)
                dialog = page.locator("[role='dialog']").last
                dialog.wait_for(state="visible", timeout=5000)

                dialog.get_by_label(re.compile(r"^\s*Nome", re.I)).first.fill(w["name"][:120], timeout=3000)
                if w["damage"]:
                    dano_inp = dialog.get_by_label(re.compile(r"^\s*Dano\s*$", re.I)).first
                    if dano_inp.count() > 0:
                        dano_inp.fill(w["damage"][:60], timeout=3000)

                # Fill FichasOP weapon combobox inputs (crit margin, crit mult, attack test, damage type, range)
                for sel_id, val in [
                    ("#sheet-weapon-type", w.get("damage_type", "")),
                    ("#sheet-weapon-range", w.get("range", "")),
                    ("#sheet-weapon-crit_margin", w.get("crit_margin", "")),
                    ("#sheet-weapon-crit", w.get("crit_mult", "")),
                    ("#sheet-weapon-attack", w.get("attack_skill", "")),
                ]:
                    if not val:
                        continue
                    try:
                        inp = dialog.locator(sel_id).first
                        if inp.count() > 0 and inp.is_visible():
                            inp.click(timeout=2000)
                            inp.fill(str(val), timeout=2000)
                            page.wait_for_timeout(150)
                            # Pick matching dropdown option (starts with value, e.g. "Pontaria\nAgilidade d20 + Pontaria")
                            opt = page.locator("[role='option']", has_text=re.compile(rf"^\s*{re.escape(str(val))}\b", re.I)).first
                            if opt.count() > 0 and opt.is_visible():
                                opt.click(timeout=1500)
                            else:
                                inp.press("Enter")
                            page.wait_for_timeout(100)
                    except Exception:
                        pass

                if w["details"]:
                    det_inp = dialog.get_by_label(re.compile(r"Detalhes", re.I)).first
                    if det_inp.count() > 0:
                        det_inp.fill(w["details"][:2000], timeout=3000)

                save_btn = dialog.get_by_role("button", name=re.compile(r"^\s*Salvar\s*$", re.I)).first
                if save_btn.count() > 0 and not save_btn.is_disabled():
                    save_btn.scroll_into_view_if_needed(timeout=3000)
                    save_btn.click(timeout=4000)
                    dialog.wait_for(state="hidden", timeout=6000)
                else:
                    _close_any_dialog(page)
                page.wait_for_timeout(200)
            except Exception:
                _close_any_dialog(page)

    # --- Sheet Editor: Itens / Inventário ---
    _dismiss_initial_overlays(page, max_rounds=4)
    if char["inventory"]:
        log(f"    Adicionando {len(char['inventory'])} item(ns) no inventário...")
        try:
            itens_tab = page.get_by_role("tab", name=re.compile(r"Itens", re.I)).first
            if itens_tab.count() > 0 and itens_tab.is_visible():
                itens_tab.click(timeout=3000)
                page.wait_for_timeout(200)
        except Exception:
            pass

        for it in char["inventory"]:
            try:
                if _try_add_from_library(page, "Adicionar Item", it["n"]):
                    continue
                add_btn = page.get_by_role("button", name=re.compile(r"Adicionar Item", re.I)).first
                add_btn.scroll_into_view_if_needed(timeout=3000)
                add_btn.click(timeout=4000)
                page.wait_for_timeout(250)
                criar_btn = page.get_by_role("button", name=re.compile(r"Criar item", re.I)).first
                if criar_btn.count() > 0 and criar_btn.is_visible():
                    criar_btn.click(timeout=4000)
                dialog = page.locator("[role='dialog']").last
                dialog.wait_for(state="visible", timeout=5000)

                dialog.get_by_label(re.compile(r"^\s*Nome", re.I)).first.fill(it["n"][:120], timeout=3000)
                esp_inp = dialog.get_by_label(re.compile(r"Espa[çc]os", re.I)).first
                if esp_inp.count() > 0:
                    esp_inp.fill(str(it.get("esp", 1)), timeout=3000)
                cat_inp = dialog.get_by_label(re.compile(r"Categoria", re.I)).first
                if cat_inp.count() > 0:
                    cat_inp.fill(CAT_TO_NUM.get(str(it.get("cat", "0")).upper(), "0"), timeout=3000)
                if it.get("d"):
                    det_inp = dialog.get_by_label(re.compile(r"Detalhes", re.I)).first
                    if det_inp.count() > 0:
                        det_inp.fill(it["d"][:2000], timeout=3000)

                save_btn = dialog.get_by_role("button", name=re.compile(r"^\s*Salvar\s*$", re.I)).first
                if save_btn.count() > 0 and not save_btn.is_disabled():
                    save_btn.scroll_into_view_if_needed(timeout=3000)
                    save_btn.click(timeout=4000)
                    dialog.wait_for(state="hidden", timeout=6000)
                else:
                    _close_any_dialog(page)
                page.wait_for_timeout(200)
            except Exception:
                _close_any_dialog(page)

    # --- Sheet Editor: Habilidades & Poderes Paranormais ---
    _dismiss_initial_overlays(page, max_rounds=4)
    if char["abilities"]:
        # Collect already-present ability names (auto-granted by Classe, Origem, Trilha) to avoid duplicates
        existing_text = ""
        try:
            for tab_lbl in ["Habilidades", "Poderes", "Paranormais"]:
                t = page.get_by_role("tab", name=re.compile(rf"^\s*{tab_lbl}\s*$", re.I)).first
                if t.count() > 0 and t.is_visible():
                    t.click(timeout=2000)
                    page.wait_for_timeout(150)
                    existing_text += "\n" + (page.locator("main[data-sheet-screen]").inner_text() or "")
            # Switch back to "Habilidades" tab where button[aria-label="Adicionar habilidade"] lives!
            hab_tab = page.get_by_role("tab", name=re.compile(r"^\s*Habilidades\s*$", re.I)).first
            if hab_tab.count() > 0 and hab_tab.is_visible():
                hab_tab.click(timeout=2000)
                page.wait_for_timeout(200)
        except Exception:
            pass
        existing_low = existing_text.lower()

        log(f"    Adicionando {len(char['abilities'])} habilidade(s)/poder(es) (catálogo oficial + homebrew, sem duplicar)...")
        for h in char["abilities"]:
            try:
                clean_q = _clean_catalog_query(h["n"]).rstrip(".")
                # Skip if already auto-granted by Classe/Origem/Trilha
                if clean_q and len(clean_q) >= 4 and clean_q.lower() in existing_low:
                    continue

                # FichasOP auto-switches to 'Paranormais'/'Poderes' after adding a power; switch back to 'Habilidades' so the '+' button is always present
                try:
                    if page.locator('button[aria-label="Adicionar habilidade"], button[title="Adicionar habilidade"]').count() == 0:
                        hab_tab = page.get_by_role("tab", name=re.compile(r"^\s*Habilidades\s*$", re.I)).first
                        if hab_tab.count() > 0 and hab_tab.is_visible():
                            hab_tab.click(timeout=2000)
                            page.wait_for_timeout(200)
                except Exception:
                    pass

                if _try_add_from_library(page, "Adicionar habilidade", h["n"]):
                    existing_low += "\n" + clean_q.lower()
                    continue

                # Fallback: Criar habilidade (homebrew / custom) using exact input IDs
                add_btn = page.locator('button[aria-label="Adicionar habilidade"], button[title="Adicionar habilidade"]').first
                if add_btn.count() == 0:
                    add_btn = page.get_by_role("button", name=re.compile(r"Adicionar habilidade", re.I)).first
                add_btn.scroll_into_view_if_needed(timeout=3000)
                add_btn.click(timeout=4000)
                page.wait_for_timeout(250)
                criar_btn = page.get_by_role("button", name=re.compile(r"Criar habilidade", re.I)).first
                if criar_btn.count() > 0 and criar_btn.is_visible():
                    criar_btn.click(timeout=4000)
                dialog = page.locator("[role='dialog']").last
                dialog.wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(200)

                dialog.locator("#sheet-ability-name").fill(h["n"][:120], timeout=3000)
                desc_text = (h.get("d") or "").strip() or h["n"]
                dialog.locator("#sheet-ability-description").fill(desc_text[:3000], timeout=3000)

                # If first line is a paranormal element, tag category as Poder paranormal + element
                first_line = desc_text.splitlines()[0].strip().upper() if desc_text.splitlines() else ""
                if first_line in ("SANGUE", "MORTE", "ENERGIA", "CONHECIMENTO", "MEDO"):
                    try:
                        cat_sel = dialog.locator("#sheet-ability-category")
                        if cat_sel.count() > 0:
                            cat_sel.select_option(label=re.compile(r"Poder paranormal", re.I))
                        el_sel = dialog.locator("#sheet-ability-element")
                        if el_sel.count() > 0 and first_line != "MEDO":
                            el_sel.select_option(label=re.compile(first_line, re.I))
                    except Exception:
                        pass

                save_btn = dialog.get_by_role("button", name=re.compile(r"^\s*Adicionar\s*$", re.I)).first
                if save_btn.count() > 0 and not save_btn.is_disabled():
                    save_btn.scroll_into_view_if_needed(timeout=3000)
                    save_btn.click(timeout=5000)
                    dialog.wait_for(state="hidden", timeout=8000)
                    existing_low += "\n" + clean_q.lower()
                else:
                    _close_any_dialog(page)
                page.wait_for_timeout(200)
            except Exception:
                _close_any_dialog(page)

    # --- Sheet Editor: Rituais ---
    _dismiss_initial_overlays(page, max_rounds=4)
    if char["rituals"]:
        log(f"    Adicionando {len(char['rituals'])} ritual(is) (catálogo oficial + homebrew)...")
        for r in char["rituals"]:
            try:
                if _try_add_from_library(page, "Adicionar ritual", r["n"]):
                    continue

                # Fallback: Criar ritual (homebrew / custom) using exact IDs
                add_btn = page.locator('button[aria-label="Adicionar ritual"], button[title="Adicionar ritual"]').first
                if add_btn.count() == 0:
                    add_btn = page.get_by_role("button", name=re.compile(r"Adicionar ritual", re.I)).first
                add_btn.scroll_into_view_if_needed(timeout=3000)
                add_btn.click(timeout=4000)
                page.wait_for_timeout(250)
                criar_btn = page.get_by_role("button", name=re.compile(r"Criar ritual", re.I)).first
                if criar_btn.count() > 0 and criar_btn.is_visible():
                    criar_btn.click(timeout=4000)
                dialog = page.locator("[role='dialog']").last
                dialog.wait_for(state="visible", timeout=5000)
                page.wait_for_timeout(200)

                details = _parse_ritual_details(r)
                dialog.locator("#sheet-ritual-name").fill(r["n"][:120], timeout=3000)

                for sel_id, val in [
                    ("#sheet-ritual-circle", details["circle"]),
                    ("#sheet-ritual-casting", details["casting"]),
                    ("#sheet-ritual-range", details["range"]),
                    ("#sheet-ritual-target", details["target"]),
                    ("#sheet-ritual-duration", details["duration"]),
                    ("#sheet-ritual-resistance", details["resistance"]),
                ]:
                    if not val:
                        continue
                    try:
                        inp = dialog.locator(sel_id).first
                        if inp.count() > 0 and inp.is_visible():
                            inp.fill(val[:80], timeout=2000)
                    except Exception:
                        pass

                if r.get("el"):
                    try:
                        el_cb = dialog.get_by_role("checkbox", name=re.compile(rf"^\s*{re.escape(r['el'])}\s*$", re.I)).first
                        if el_cb.count() > 0 and el_cb.is_visible() and not el_cb.is_checked():
                            el_cb.click(timeout=2000)
                    except Exception:
                        pass

                dialog.locator("#sheet-ritual-effect").fill(details["effect"][:3000], timeout=3000)

                if details["discente_pe"]:
                    try:
                        dialog.locator("#sheet-ritual-discente_pe").fill(details["discente_pe"], timeout=1500)
                    except Exception:
                        pass
                if details["discente_effect"]:
                    try:
                        dialog.locator("#sheet-ritual-discente_effect").fill(details["discente_effect"][:1500], timeout=1500)
                    except Exception:
                        pass
                if details["verdadeiro_pe"]:
                    try:
                        dialog.locator("#sheet-ritual-verdadeiro_pe").fill(details["verdadeiro_pe"], timeout=1500)
                    except Exception:
                        pass
                if details["verdadeiro_effect"]:
                    try:
                        dialog.locator("#sheet-ritual-verdadeiro_effect").fill(details["verdadeiro_effect"][:1500], timeout=1500)
                    except Exception:
                        pass

                save_btn = dialog.get_by_role("button", name=re.compile(r"^\s*Criar\s*$", re.I)).first
                if save_btn.count() > 0 and not save_btn.is_disabled():
                    save_btn.scroll_into_view_if_needed(timeout=3000)
                    save_btn.click(timeout=5000)
                    dialog.wait_for(state="hidden", timeout=8000)
                else:
                    _close_any_dialog(page)
                page.wait_for_timeout(200)
            except Exception:
                _close_any_dialog(page)

    # --- Sheet Editor: Descrição (História, Aparência, Personalidade, Anotações) ---
    _dismiss_initial_overlays(page, max_rounds=4)
    try:
        if char["historia"] or char["aparencia"]:
            tab_hist = page.get_by_role("tab", name=re.compile(r"Hist[óo]ria", re.I)).first
            if tab_hist.count() > 0 and tab_hist.is_visible():
                tab_hist.scroll_into_view_if_needed()
                tab_hist.click()
                page.wait_for_timeout(250)
                if char["historia"]:
                    ta = page.get_by_label(re.compile(r"Hist[óo]ria", re.I)).first
                    if ta.count() > 0 and ta.is_visible():
                        ta.fill(char["historia"][:4500])
                if char["aparencia"]:
                    ta = page.get_by_label(re.compile(r"Apar[êe]ncia", re.I)).first
                    if ta.count() > 0 and ta.is_visible():
                        ta.fill(char["aparencia"][:4500])

        if char["personalidade"]:
            tab_det = page.get_by_role("tab", name=re.compile(r"Detalhes", re.I)).first
            if tab_det.count() > 0 and tab_det.is_visible():
                tab_det.click()
                page.wait_for_timeout(250)
                ta = page.get_by_label(re.compile(r"Personalidade", re.I)).first
                if ta.count() > 0 and ta.is_visible():
                    ta.fill(char["personalidade"][:4500])

        if char["anotacoes"]:
            tab_not = page.get_by_role("tab", name=re.compile(r"Anota[çc][õo]es", re.I)).first
            if tab_not.count() > 0 and tab_not.is_visible():
                tab_not.click()
                page.wait_for_timeout(250)
                ed = page.locator("[contenteditable='true']").first
                if ed.count() > 0 and ed.is_visible():
                    ed.click()
                    ed.fill(char["anotacoes"][:4800])
        page.wait_for_timeout(1200)
    except Exception:
        pass


def run_import_to_fichasop(
    backup_dir: Path,
    log: Callable[[str], None],
    on_progress: Callable[[int, int, str], None],
    stop_event: threading.Event,
) -> Dict[str, Any]:
    json_files = find_cris_json_files(backup_dir)
    if not json_files:
        return {
            "total": 0,
            "imported": 0,
            "errors": [f"Nenhum arquivo '*_dados.json' encontrado em {backup_dir}"],
            "cancelled": False,
        }

    total = len(json_files)
    log(f"Encontradas {total} ficha(s) do C.R.I.S. em {backup_dir}")

    parsed_chars: List[Dict[str, Any]] = []
    errors: List[str] = []
    for p in json_files:
        try:
            cris_data = json.loads(p.read_text(encoding="utf-8"))
            portrait = _find_portrait_near(p)
            parsed_chars.append(_parse_cris_for_fichasop(cris_data, portrait))
        except Exception as e:
            err = f"Erro ao ler {p.name}: {e}"
            errors.append(err)
            log(f"  ✗ {err}")

    if not parsed_chars:
        return {"total": total, "imported": 0, "errors": errors, "cancelled": False}

    imported = 0
    with sync_playwright() as p:
        context = _launch_browser(p, log)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            log("Abrindo o FichasOP (https://fichasop.com/fichas)...")
            page.goto(FICHASOP_HOME_URL, wait_until="domcontentloaded", timeout=30000)

            log("Aguardando você fazer login na sua conta do FichasOP...")
            on_progress(0, len(parsed_chars), "Faça login no FichasOP na janela do navegador...")

            logged_in = False
            while not stop_event.is_set():
                try:
                    if "/fichas" in page.url:
                        has_create = page.locator("a[href*='/fichas/criar']").count() > 0
                        has_sair = page.get_by_role("button", name=re.compile(r"^\s*Sair\s*$", re.I)).count() > 0
                        if has_create or has_sair:
                            logged_in = True
                            break
                except Exception:
                    pass
                time.sleep(0.8)

            if stop_event.is_set() or not logged_in:
                return {
                    "total": total,
                    "imported": 0,
                    "errors": errors,
                    "cancelled": stop_event.is_set(),
                }

            page.wait_for_timeout(800)

            for idx, char in enumerate(parsed_chars):
                if stop_event.is_set():
                    log("Importação interrompida pelo usuário.")
                    break
                try:
                    on_progress(idx, len(parsed_chars), f"Importando ({idx + 1}/{len(parsed_chars)}): {char['nome']}...")
                    log(f"[{idx + 1}/{len(parsed_chars)}] Criando ficha no FichasOP: {char['nome']}")
                    _import_single_character(page, char, log)
                    imported += 1
                    log(f"  ✓ Importado com sucesso: {char['nome']}")
                except Exception as e:
                    err = f"Erro ao importar {char['nome']}: {e}"
                    errors.append(err)
                    log(f"  ✗ {err}")

            on_progress(
                len(parsed_chars),
                len(parsed_chars),
                f"Concluído! {imported}/{len(parsed_chars)} fichas importadas no FichasOP.",
            )
            log(f"\nImportação no FichasOP finalizada! {imported} de {len(parsed_chars)} fichas importadas.")
            return {
                "total": total,
                "imported": imported,
                "errors": errors,
                "cancelled": stop_event.is_set(),
            }
        finally:
            try:
                context.close()
            except Exception:
                pass
