import base64
import os
import re
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from playwright.sync_api import BrowserContext, Page, Playwright, sync_playwright

from exporter import sanitize_filename, save_sheet_files, write_catalog_index

CRIS_AGENTS_URL = "https://crisordemparanormal.com/agentes"


JS_EXTRACT_HEADER_STATS_SKILLS = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const valOf = (el) => {
    if (!el) return '';
    if (el.tagName === 'INPUT' || el.tagName === 'TEXTAREA') return (el.value || '').trim();
    if (el.tagName === 'SELECT') {
      const opt = el.options && el.options[el.selectedIndex];
      return opt ? opt.text.trim() : (el.value || '').trim();
    }
    return clean(el.innerText || el.textContent);
  };

  // 1. Header
  const header = { personagem: '', jogador: '', origem: '', classe: '', portrait_url: '' };
  const headerEl = document.querySelector('.sheet-header-container');
  if (headerEl) {
    const img = headerEl.querySelector('img.profile-picture') || headerEl.querySelector('img');
    if (img && img.src) header.portrait_url = img.src;

    const inputs = headerEl.querySelectorAll('input.sheet-input, input, select');
    inputs.forEach((inp) => {
      const v = valOf(inp);
      const container = inp.closest('div, label') || inp.parentElement;
      const labelText = clean(
        (container && (container.querySelector('label, span, p, small')?.innerText || container.innerText)) ||
        inp.placeholder ||
        inp.getAttribute('aria-label') ||
        ''
      ).toUpperCase();

      if (labelText.includes('PERSONAGEM') && !header.personagem) header.personagem = v;
      else if (labelText.includes('JOGADOR') && !header.jogador) header.jogador = v;
      else if (labelText.includes('ORIGEM') && !header.origem) header.origem = v;
      else if (labelText.includes('CLASSE') && !header.classe) header.classe = v;
    });

    // Fallback positional if labels didn't match
    const sheetInputs = Array.from(headerEl.querySelectorAll('input.sheet-input')).map(valOf);
    if (!header.personagem && sheetInputs[0]) header.personagem = sheetInputs[0];
    if (!header.jogador && sheetInputs[1]) header.jogador = sheetInputs[1];
    if (!header.origem && sheetInputs[2]) header.origem = sheetInputs[2];
    if (!header.classe && sheetInputs[3]) header.classe = sheetInputs[3];
  }

  // 2. Stats (.sheet-stats)
  const stats = { attributes: [], vitals: [], misc: [], raw_text: '' };
  const statsEl = document.querySelector('.sheet-stats');
  if (statsEl) {
    stats.raw_text = (statsEl.innerText || '').trim();

    // Known attribute short codes in Ordem Paranormal
    const attrKeys = new Set(['AGI', 'FOR', 'INT', 'PRE', 'VIG', 'AGILIDADE', 'FORÇA', 'INTELECTO', 'PRESENÇA', 'VIGOR']);
    const seen = new Set();

    // Extract inputs/textareas with nearest label
    const fields = statsEl.querySelectorAll('input, textarea, select');
    fields.forEach((el) => {
      const v = valOf(el);
      const parent = el.closest('div, section, label') || el.parentElement;
      let lbl = '';
      if (parent) {
        const lNode = parent.querySelector('label, h3, h4, h5, span, p');
        if (lNode && lNode !== el) lbl = clean(lNode.innerText);
        if (!lbl && parent.parentElement) {
          const pNode = parent.parentElement.querySelector('label, h3, h4, h5, span, p');
          if (pNode && pNode !== el) lbl = clean(pNode.innerText);
        }
      }
      if (!lbl) lbl = clean(el.placeholder || el.getAttribute('aria-label') || el.name || '');
      const key = `${lbl}|${v}`;
      if (!lbl && !v) return;
      if (seen.has(key)) return;
      seen.add(key);

      const upper = lbl.toUpperCase();
      if (attrKeys.has(upper)) {
        stats.attributes.push({ label: upper, value: v });
      } else if (el.tagName === 'TEXTAREA' || v.length > 20) {
        stats.misc.push({ label: lbl || 'Informação', value: v });
      } else {
        stats.vitals.push({ label: lbl || 'Status', value: v });
      }
    });

    // Also try reading SVG/canvas or button-based attribute wheel values (AGI, FOR, INT, PRE, VIG)
    if (stats.attributes.length === 0) {
      const attrNodes = statsEl.querySelectorAll('[class*="attr"], [class*="attribute"]');
      attrNodes.forEach((node) => {
        const txt = clean(node.innerText);
        const m = txt.match(/\b(AGI|FOR|INT|PRE|VIG)\b[^\d-]*(-?\d+)/i) || txt.match(/(-?\d+)[^\w]*(AGI|FOR|INT|PRE|VIG)\b/i);
        if (m) {
          const isNumFirst = /^-?\d+$/.test(m[1]);
          const label = (isNumFirst ? m[2] : m[1]).toUpperCase();
          const value = isNumFirst ? m[1] : m[2];
          if (!stats.attributes.some((a) => a.label === label)) {
            stats.attributes.push({ label, value });
          }
        }
      });
    }
  }

  // 3. Skills (.sheet-skills)
  const skills_headers = ['Perícia', 'Atributo', 'Bônus', 'Treino', 'Outros'];
  const skills = [];
  const skillsEl = document.querySelector('.sheet-skills');
  if (skillsEl) {
    const table = skillsEl.querySelector('table');
    if (table) {
      table.querySelectorAll('tbody tr').forEach((tr) => {
        const rawCells = [];
        tr.querySelectorAll('td').forEach((td) => {
          const inp = td.querySelector('input, select');
          if (inp) {
            rawCells.push(valOf(inp));
          } else {
            rawCells.push(clean(td.innerText));
          }
        });

        // Drop leading empty/dice-button column if present
        while (rawCells.length > 5 && rawCells[0] === '') {
          rawCells.shift();
        }
        if (rawCells.length === 0 || !rawCells.some((c) => c !== '')) return;

        const name = rawCells[0] || '';

        // Atributo cell often looks like "( AGI ) AGI FOR INT PRE VIG" -> extract "AGI"
        let attr = rawCells[1] || '';
        const attrParen = attr.match(/\(\s*([A-ZÀ-Ú]{2,4})\s*\)/i);
        if (attrParen) {
          attr = attrParen[1].toUpperCase();
        } else {
          const attrFirst = attr.match(/\b(AGI|FOR|INT|PRE|VIG)\b/i);
          if (attrFirst) attr = attrFirst[1].toUpperCase();
        }

        // Bônus cell often looks like "( 15 )" -> "+15" or "0"
        let bonus = rawCells[2] || '0';
        const bonusNum = bonus.match(/-?\d+/);
        if (bonusNum) {
          const n = parseInt(bonusNum[0], 10);
          bonus = n > 0 ? `+${n}` : `${n}`;
        }

        // Treino cell often looks like "15 0 5 10 15" -> extract first number "15"
        let treino = rawCells[3] || '0';
        const treinoNum = treino.match(/^\s*(-?\d+)/);
        if (treinoNum) {
          const t = parseInt(treinoNum[1], 10);
          const labels = { 0: 'Destreinado', 5: 'Treinado (+5)', 10: 'Veterano (+10)', 15: 'Expert (+15)' };
          treino = labels[t] || (t > 0 ? `+${t}` : `${t}`);
        }

        // Outros cell
        let outros = rawCells[4] || '0';
        const outrosNum = outros.match(/-?\d+/);
        if (outrosNum) {
          const o = parseInt(outrosNum[0], 10);
          outros = o > 0 ? `+${o}` : `${o}`;
        }

        skills.push({
          name,
          attribute: attr,
          bonus,
          training: treino,
          other: outros,
          cells: [name, attr, bonus, treino, outros],
        });
      });
    }
  }

  return { header, stats, skills_headers, skills };
}
"""


JS_EXTRACT_ACTIVE_TAB = r"""
() => {
  const clean = (s) => (s || '').replace(/\s+/g, ' ').trim();
  const stripUiWords = (text) => {
    const uiOnly = /^(remover|editar|excluir|duplicar|ver mais|ver menos|fechar|cancelar|salvar|novo ataque|nova habilidade|novo ritual|novo item)$/i;
    const lines = (text || '').split(/\r?\n/).map((l) => l.trim());
    const filtered = lines.filter((l) => !uiOnly.test(l));
    // Collapse excessive blank lines
    return filtered.join('\n').replace(/\n{3,}/g, '\n\n').trim();
  };

  const container = document.querySelector('.sheet-tab-container') || document.querySelector('.sheet-tab');
  if (!container) return { cards: [], fields: [], raw_text: '' };

  // Find tab content area excluding the nav bar and UI action buttons
  const clone = container.cloneNode(true);
  const nav = clone.querySelector('.tab-nav-container');
  if (nav) nav.remove();
  clone.querySelectorAll('button').forEach((b) => b.remove());

  const blockTags = new Set(['DIV', 'P', 'BR', 'LI', 'TR', 'SECTION', 'ARTICLE', 'HEADER', 'FOOTER', 'H1', 'H2', 'H3', 'H4', 'H5', 'H6']);
  const extractTextWithBreaks = (node) => {
    if (!node) return '';
    if (node.nodeType === Node.TEXT_NODE) return node.nodeValue || '';
    if (node.nodeType !== Node.ELEMENT_NODE) return '';
    if (node.tagName === 'BR') return '\n';
    let out = '';
    for (const child of node.childNodes) {
      out += extractTextWithBreaks(child);
    }
    if (blockTags.has(node.tagName)) return '\n' + out + '\n';
    return out;
  };

  const cards = [];
  const cardEls = container.querySelectorAll('.card');
  cardEls.forEach((card) => {
    // Work on a detached clone so we can strip buttons ("Remover", "Editar", etc.) without touching the live page
    const cardClone = card.cloneNode(true);
    cardClone.querySelectorAll('button, [role="button"]').forEach((el) => el.remove());

    const titleEl = cardClone.querySelector('h1, h2, h3, h4, .title, .name, .card-title, strong');
    const title = titleEl ? clean(titleEl.textContent) : '';
    const subEl = cardClone.querySelector('.subtitle, .type, .category, .cost, small');
    const subtitle = subEl && subEl !== titleEl ? clean(subEl.textContent) : '';

    // Remove title/subtitle nodes before reading body so they aren't duplicated
    if (titleEl) titleEl.remove();
    if (subEl && subEl !== titleEl) subEl.remove();

    const rawBody = extractTextWithBreaks(cardClone);
    const body = stripUiWords(rawBody);

    if (title || body) {
      cards.push({ title, subtitle, body });
    }
  });

  // Collect labeled textareas / inputs (especially Descrição tab)
  const fields = [];
  const textareas = container.querySelectorAll('textarea');
  textareas.forEach((ta) => {
    const parent = ta.closest('div, section, label') || ta.parentElement;
    let label = '';
    if (parent) {
      const lEl = parent.querySelector('label, h3, h4, h5, span, p');
      if (lEl) label = clean(lEl.innerText);
    }
    if (!label) label = clean(ta.placeholder || ta.getAttribute('aria-label') || 'Texto');
    fields.push({ label, value: (ta.value || '').trim() });
  });

  const raw_text = stripUiWords(clone.innerText || clone.textContent || '');
  return { cards, fields, raw_text };
}
"""


JS_EXTRACT_VUE_STATE = r"""
() => {
  const safeClone = (obj, depth = 0, seen = new WeakSet()) => {
    if (depth > 6 || obj === null || obj === undefined) return obj;
    const t = typeof obj;
    if (t === 'string' || t === 'number' || t === 'boolean') return obj;
    if (t === 'function' || t === 'symbol') return undefined;
    if (obj instanceof Date) return obj.toISOString();
    if (typeof obj === 'object') {
      if (seen.has(obj)) return undefined;
      if (obj instanceof Node || obj instanceof Window) return undefined;
      seen.add(obj);
      if (Array.isArray(obj)) {
        return obj.slice(0, 200).map((item) => safeClone(item, depth + 1, seen)).filter((x) => x !== undefined);
      }
      const out = {};
      const keys = Object.keys(obj).slice(0, 120);
      for (const k of keys) {
        if (k.startsWith('__') || k.startsWith('$') || k.startsWith('_')) continue;
        try {
          const v = safeClone(obj[k], depth + 1, seen);
          if (v !== undefined) out[k] = v;
        } catch (e) {}
      }
      return out;
    }
    return undefined;
  };

  try {
    const sheetEl = document.querySelector('.character-sheet') || document.querySelector('.main-content');
    let comp = sheetEl && sheetEl.__vueParentComponent;
    const found = {};
    let hops = 0;
    while (comp && hops < 6) {
      const st = comp.setupState || comp.data || {};
      for (const k of Object.keys(st)) {
        const lk = k.toLowerCase();
        if (
          lk.includes('char') ||
          lk.includes('agent') ||
          lk.includes('sheet') ||
          lk.includes('ficha') ||
          lk.includes('personagem')
        ) {
          const val = st[k];
          const unwrapped = val && typeof val === 'object' && 'value' in val ? val.value : val;
          if (unwrapped && typeof unwrapped === 'object') {
            found[k] = safeClone(unwrapped);
          }
        }
      }
      if (Object.keys(found).length > 0) break;
      comp = comp.parent;
      hops++;
    }
    return Object.keys(found).length > 0 ? found : null;
  } catch (e) {
    return null;
  }
}
"""


def _get_profile_dir() -> Path:
    base = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "ExportCris" / "browser_profile"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _launch_browser(p: Playwright, log: Callable[[str], None]) -> BrowserContext:
    profile_dir = _get_profile_dir()
    launch_kwargs = dict(
        user_data_dir=str(profile_dir),
        headless=False,
        viewport={"width": 1366, "height": 860},
        args=["--disable-blink-features=AutomationControlled"],
        ignore_default_args=["--enable-automation"],
    )

    last_err: Optional[Exception] = None
    for channel, label in [("chrome", "Google Chrome"), ("msedge", "Microsoft Edge")]:
        try:
            log(f"Abrindo {label}...")
            return p.chromium.launch_persistent_context(channel=channel, **launch_kwargs)
        except Exception as e:
            last_err = e

    # Fallback to bundled chromium if installed
    try:
        log("Abrindo Chromium...")
        return p.chromium.launch_persistent_context(**launch_kwargs)
    except Exception as e:
        raise RuntimeError(
            f"Não foi possível abrir Chrome nem Edge neste computador. Detalhe: {last_err or e}"
        )


def _download_image(url: str) -> Tuple[Optional[bytes], str]:
    if not url or url.startswith("data:"):
        return None, "png"
    try:
        resp = requests.get(url, timeout=15)
        if resp.status_code == 200 and resp.content:
            ctype = (resp.headers.get("Content-Type") or "").lower()
            if "jpeg" in ctype or "jpg" in ctype:
                ext = "jpg"
            elif "webp" in ctype:
                ext = "webp"
            elif "gif" in ctype:
                ext = "gif"
            else:
                ext = "png"
            return resp.content, ext
    except Exception:
        pass
    return None, "png"


def _render_pdf_via_cdp(context: BrowserContext, html_content: str, pdf_path: str) -> bool:
    pdf_page: Optional[Page] = None
    try:
        pdf_page = context.new_page()
        pdf_page.set_content(html_content, wait_until="load")
        pdf_page.wait_for_timeout(200)
        cdp = context.new_cdp_session(pdf_page)
        result = cdp.send(
            "Page.printToPDF",
            {
                "printBackground": True,
                "preferCSSPageSize": True,
                "marginTop": 0.4,
                "marginBottom": 0.4,
                "marginLeft": 0.4,
                "marginRight": 0.4,
            },
        )
        pdf_bytes = base64.b64decode(result["data"])
        Path(pdf_path).write_bytes(pdf_bytes)
        return True
    except Exception:
        return False
    finally:
        if pdf_page:
            try:
                pdf_page.close()
            except Exception:
                pass


def _wait_sheet_loaded(page: Page, timeout_ms: int = 25000) -> None:
    page.wait_for_url(re.compile(r"/agente/"), timeout=timeout_ms)
    try:
        page.locator(".loading-container .lds-dual-ring").wait_for(state="hidden", timeout=timeout_ms)
    except Exception:
        pass
    page.locator(".character-sheet").wait_for(state="visible", timeout=timeout_ms)
    page.wait_for_timeout(600)


def _extract_current_sheet(page: Page, card_meta: Dict[str, str]) -> Dict[str, Any]:
    url = page.url
    parsed_path = urlparse(url).path.rstrip("/")
    agent_id = parsed_path.split("/")[-1] if "/agente/" in parsed_path else "desconhecido"

    base_data = page.evaluate(JS_EXTRACT_HEADER_STATS_SKILLS)
    raw_vue = page.evaluate(JS_EXTRACT_VUE_STATE)

    # Iterate through all sheet tabs
    tabs_data: Dict[str, Any] = {}
    tab_buttons = page.locator(".sheet-tab-container .tab-nav-container button.tab")
    tab_count = tab_buttons.count()

    for t_idx in range(tab_count):
        btn = tab_buttons.nth(t_idx)
        tab_name = (btn.inner_text() or f"ABA_{t_idx + 1}").strip()
        try:
            btn.click()
            page.wait_for_timeout(350)

            # Expand any collapsed "show-more" details inside the active tab
            show_more_btns = page.locator(".sheet-tab-container button.show-more")
            sm_count = show_more_btns.count()
            for sm_idx in range(min(sm_count, 60)):
                try:
                    sm_btn = show_more_btns.nth(sm_idx)
                    if sm_btn.is_visible():
                        sm_btn.click(timeout=500)
                except Exception:
                    pass
            if sm_count > 0:
                page.wait_for_timeout(200)

            tabs_data[tab_name] = page.evaluate(JS_EXTRACT_ACTIVE_TAB)
        except Exception as e:
            tabs_data[tab_name] = {"error": str(e), "cards": [], "fields": [], "raw_text": ""}

    return {
        "id": agent_id,
        "url": url,
        "exported_at": datetime.now().strftime("%d/%m/%Y %H:%M:%S"),
        "card_name": card_meta.get("name", ""),
        "card_class": card_meta.get("class", ""),
        "card_register_date": card_meta.get("register_date", ""),
        "card_img": card_meta.get("img", ""),
        "header": base_data.get("header", {}),
        "stats": base_data.get("stats", {}),
        "skills_headers": base_data.get("skills_headers", []),
        "skills": base_data.get("skills", []),
        "tabs": tabs_data,
        "raw_vue_state": raw_vue,
    }


def run_export(
    output_dir: Path,
    save_pdf: bool,
    save_json: bool,
    save_html: bool,
    save_image: bool,
    log: Callable[[str], None],
    on_progress: Callable[[int, int, str], None],
    stop_event: threading.Event,
) -> Dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    exported_summary: List[Dict[str, Any]] = []
    errors: List[str] = []

    with sync_playwright() as p:
        context = _launch_browser(p, log)
        try:
            page = context.pages[0] if context.pages else context.new_page()
            log("Abrindo o C.R.I.S. na página de Agentes...")
            page.goto(CRIS_AGENTS_URL, wait_until="domcontentloaded", timeout=30000)

            log("Aguardando você fazer login na janela do navegador...")
            on_progress(0, 1, "Faça login no C.R.I.S. na janela do navegador...")

            # Wait until logged in and agents page is visible
            logged_in = False
            while not stop_event.is_set():
                try:
                    # Check if we are on /agentes and cards or "Agentes:" heading appeared
                    if "/agentes" in page.url:
                        has_cards = page.locator(".agents-container .cards-container .card").count() > 0
                        has_heading = page.locator(".agents-container h3").count() > 0
                        has_login_btn = page.locator("nav button:has-text('LOGIN'), header button:has-text('LOGIN')").count() > 0
                        if has_cards or (has_heading and not has_login_btn):
                            logged_in = True
                            break
                    else:
                        # If user logged in on home page, automatically check if LOGIN button disappeared
                        has_login_btn = page.locator("button:has-text('LOGIN')").count() > 0
                        has_agentes_link = page.locator("a[href='/agentes'], a:has-text('Agentes')").count() > 0
                        if not has_login_btn and has_agentes_link and "crisordemparanormal.com" in page.url:
                            log("Login detectado! Indo para a aba de Agentes...")
                            page.goto(CRIS_AGENTS_URL, wait_until="domcontentloaded", timeout=30000)
                except Exception:
                    pass
                time.sleep(0.8)

            if stop_event.is_set():
                log("Exportação cancelada pelo usuário.")
                return {"total": 0, "exported": 0, "errors": errors, "cancelled": True}

            if not logged_in:
                return {"total": 0, "exported": 0, "errors": ["Login não concluído."], "cancelled": False}

            page.wait_for_timeout(1200)
            cards_loc = page.locator(".agents-container .cards-container .card")
            total = cards_loc.count()
            log(f"Encontradas {total} fichas na sua conta!")

            if total == 0:
                on_progress(1, 1, "Nenhuma ficha encontrada.")
                return {"total": 0, "exported": 0, "errors": errors, "cancelled": False}

            for idx in range(total):
                if stop_event.is_set():
                    log("Exportação interrompida pelo usuário.")
                    break

                try:
                    # Make sure we are back on /agentes with cards visible
                    if "/agentes" not in page.url:
                        page.goto(CRIS_AGENTS_URL, wait_until="domcontentloaded", timeout=30000)
                    page.locator(".agents-container .cards-container .card").first.wait_for(
                        state="visible", timeout=20000
                    )
                    page.wait_for_timeout(400)

                    card = page.locator(".agents-container .cards-container .card").nth(idx)
                    card_meta = {
                        "name": card.locator(".name").inner_text().strip() if card.locator(".name").count() else f"Agente_{idx + 1}",
                        "class": card.locator(".class").inner_text().strip() if card.locator(".class").count() else "",
                        "register_date": card.locator(".register-date").inner_text().strip() if card.locator(".register-date").count() else "",
                        "img": card.locator("img.card-img").get_attribute("src") if card.locator("img.card-img").count() else "",
                    }

                    agent_label = card_meta["name"]
                    on_progress(idx, total, f"Exportando ({idx + 1}/{total}): {agent_label}...")
                    log(f"[{idx + 1}/{total}] Abrindo ficha: {agent_label}")

                    open_btn = card.locator("button.button-primary.card-button")
                    if open_btn.count() == 0:
                        open_btn = card.locator("button:has-text('Acessar Ficha')")
                    open_btn.first.click()

                    _wait_sheet_loaded(page)
                    sheet = _extract_current_sheet(page, card_meta)

                    portrait_url = sheet.get("header", {}).get("portrait_url") or card_meta.get("img") or ""
                    portrait_bytes, portrait_ext = _download_image(portrait_url)

                    paths = save_sheet_files(
                        output_root=output_dir,
                        sheet=sheet,
                        portrait_bytes=portrait_bytes,
                        portrait_ext=portrait_ext,
                        save_json=save_json,
                        save_html=save_html,
                        save_image=save_image,
                    )

                    pdf_ok = False
                    if save_pdf:
                        pdf_ok = _render_pdf_via_cdp(context, paths["html_content"], paths["pdf_target"])
                        if not pdf_ok:
                            log(f"  Aviso: não foi possível gerar o PDF de {agent_label}, mas HTML/JSON foram salvos.")

                    rel_folder = Path(paths["folder"]).relative_to(output_dir).as_posix()
                    exported_summary.append(
                        {
                            "id": sheet.get("id", ""),
                            "name": sheet.get("header", {}).get("personagem") or agent_label,
                            "class": sheet.get("header", {}).get("classe") or card_meta.get("class", ""),
                            "rel_pdf": f"{rel_folder}/{Path(paths['pdf_target']).name}" if pdf_ok else "",
                            "rel_html": f"{rel_folder}/{Path(paths['html']).name}" if "html" in paths else "",
                            "rel_json": f"{rel_folder}/{Path(paths['json']).name}" if "json" in paths else "",
                            "rel_img": f"{rel_folder}/{Path(paths['image']).name}" if "image" in paths else "",
                        }
                    )
                    log(f"  ✓ Salvo com sucesso em {rel_folder}/")

                    # Return to /agentes for next sheet
                    page.goto(CRIS_AGENTS_URL, wait_until="domcontentloaded", timeout=30000)

                except Exception as e:
                    err_msg = f"Erro na ficha #{idx + 1}: {e}"
                    errors.append(err_msg)
                    log(f"  ✗ {err_msg}")
                    try:
                        page.goto(CRIS_AGENTS_URL, wait_until="domcontentloaded", timeout=30000)
                    except Exception:
                        pass

            index_path = write_catalog_index(output_dir, exported_summary)
            on_progress(total, total, f"Concluído! {len(exported_summary)}/{total} fichas exportadas.")
            log(f"\nBackup finalizado! Catálogo salvo em: {index_path}")

            return {
                "total": total,
                "exported": len(exported_summary),
                "errors": errors,
                "index_path": str(index_path),
                "cancelled": stop_event.is_set(),
            }
        finally:
            try:
                context.close()
            except Exception:
                pass


def parse_cris_links(raw_text: str) -> List[str]:
    """Extract unique C.R.I.S. agent URLs from arbitrary pasted text (lines, commas, WhatsApp messages)."""
    if not raw_text:
        return []
    matches = re.findall(r"https?://(?:www\.)?crisordemparanormal\.com/agente/[A-Za-z0-9_-]+", raw_text)
    seen = set()
    unique: List[str] = []
    for url in matches:
        clean_url = url.rstrip("/")
        if clean_url not in seen:
            seen.add(clean_url)
            unique.append(clean_url)
    return unique


def run_export_from_links(
    links: List[str],
    output_dir: Path,
    player_name: str,
    save_pdf: bool,
    save_json: bool,
    save_html: bool,
    save_image: bool,
    log: Callable[[str], None],
    on_progress: Callable[[int, int, str], None],
    stop_event: threading.Event,
) -> Dict[str, Any]:
    clean_links = [u.strip().rstrip("/") for u in links if u and u.strip()]
    if not clean_links:
        return {
            "total": 0,
            "exported": 0,
            "errors": ["Nenhum link válido do C.R.I.S. encontrado."],
            "target_dir": str(output_dir),
            "cancelled": False,
        }

    safe_player = sanitize_filename(player_name, fallback="") if (player_name or "").strip() else ""
    target_root = (output_dir / safe_player) if safe_player else output_dir
    target_root.mkdir(parents=True, exist_ok=True)

    exported_summary: List[Dict[str, Any]] = []
    errors: List[str] = []
    total = len(clean_links)

    log(f"Iniciando exportação de {total} link(s) para: {target_root}")

    with sync_playwright() as p:
        context = _launch_browser(p, log)
        try:
            page = context.pages[0] if context.pages else context.new_page()

            for idx, url in enumerate(clean_links):
                if stop_event.is_set():
                    log("Exportação cancelada pelo usuário.")
                    break

                try:
                    on_progress(idx, total, f"Exportando link ({idx + 1}/{total})...")
                    log(f"[{idx + 1}/{total}] Abrindo link: {url}")

                    page.goto(url, wait_until="domcontentloaded", timeout=30000)
                    _wait_sheet_loaded(page, timeout_ms=25000)

                    sheet = _extract_current_sheet(page, card_meta={})
                    agent_label = sheet.get("header", {}).get("personagem") or f"Agente_{idx + 1}"
                    on_progress(idx, total, f"Salvando ({idx + 1}/{total}): {agent_label}...")

                    portrait_url = sheet.get("header", {}).get("portrait_url") or ""
                    portrait_bytes, portrait_ext = _download_image(portrait_url)

                    paths = save_sheet_files(
                        output_root=target_root,
                        sheet=sheet,
                        portrait_bytes=portrait_bytes,
                        portrait_ext=portrait_ext,
                        save_json=save_json,
                        save_html=save_html,
                        save_image=save_image,
                    )

                    pdf_ok = False
                    if save_pdf:
                        pdf_ok = _render_pdf_via_cdp(context, paths["html_content"], paths["pdf_target"])
                        if not pdf_ok:
                            log(f"  Aviso: não foi possível gerar o PDF de {agent_label}, mas HTML/JSON foram salvos.")

                    rel_folder = Path(paths["folder"]).relative_to(target_root).as_posix()
                    exported_summary.append(
                        {
                            "id": sheet.get("id", ""),
                            "name": agent_label,
                            "class": sheet.get("header", {}).get("classe", ""),
                            "rel_pdf": f"{rel_folder}/{Path(paths['pdf_target']).name}" if pdf_ok else "",
                            "rel_html": f"{rel_folder}/{Path(paths['html']).name}" if "html" in paths else "",
                            "rel_json": f"{rel_folder}/{Path(paths['json']).name}" if "json" in paths else "",
                            "rel_img": f"{rel_folder}/{Path(paths['image']).name}" if "image" in paths else "",
                        }
                    )
                    log(f"  ✓ Salvo em {rel_folder}/")

                except Exception as e:
                    err_msg = f"Erro no link #{idx + 1} ({url}): {e} (verifique se a ficha está pública)"
                    errors.append(err_msg)
                    log(f"  ✗ {err_msg}")

            index_path = write_catalog_index(target_root, exported_summary)
            on_progress(total, total, f"Concluído! {len(exported_summary)}/{total} fichas exportadas.")
            log(f"\nExportação por links finalizada! Catálogo salvo em: {index_path}")

            return {
                "total": total,
                "exported": len(exported_summary),
                "errors": errors,
                "index_path": str(index_path),
                "target_dir": str(target_root),
                "cancelled": stop_event.is_set(),
            }
        finally:
            try:
                context.close()
            except Exception:
                pass
