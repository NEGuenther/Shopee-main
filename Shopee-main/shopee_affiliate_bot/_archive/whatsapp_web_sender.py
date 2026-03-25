import os
import time
import logging

from playwright.sync_api import sync_playwright, TimeoutError as PlaywrightTimeoutError

logger = logging.getLogger(__name__)


def _wait_for_login(page, timeout_ms: int):
    try:
        page.locator("#side").first.wait_for(state="visible", timeout=timeout_ms)
    except PlaywrightTimeoutError as error:
        raise RuntimeError(
            "WhatsApp Web não autenticado. Abra a janela, leia o QR Code e tente novamente."
        ) from error


def _open_group_chat(page, group_name: str, timeout_ms: int):
    search_input = page.locator(
        'input[role="textbox"][aria-label="Pesquisar ou começar uma nova conversa"]'
    ).first
    search_input.wait_for(state="visible", timeout=timeout_ms)
    search_input.click()
    search_input.fill(group_name)
    page.wait_for_timeout(1200)

    group_result = page.locator(f'#pane-side [title="{group_name}"]').first
    if group_result.count() > 0:
        group_result.click(timeout=timeout_ms)
    else:
        logger.warning("Resultado por title não encontrado; clicando no primeiro item da lista.")
        page.locator('#pane-side div[tabindex="-1"]').first.click(timeout=timeout_ms)

    page.locator(f'#main header [title="{group_name}"]').first.wait_for(state="visible", timeout=timeout_ms)


def _message_box(page, timeout_ms: int):
    try:
        placeholder = page.locator('#main div:has-text("Digite uma mensagem")').first
        placeholder.wait_for(state="visible", timeout=timeout_ms)
        placeholder.click()
    except PlaywrightTimeoutError:
        logger.warning("Placeholder 'Digite uma mensagem' não encontrado; seguindo para textbox direta.")

    return page.locator('#main div[role="textbox"][contenteditable="true"]').last


def _send_message(page, message: str, timeout_ms: int):
    box = _message_box(page, timeout_ms)
    box.wait_for(state="visible", timeout=timeout_ms)
    box.click()

    lines = message.splitlines()
    for idx, line in enumerate(lines):
        if line:
            box.type(line)
        if idx < len(lines) - 1:
            box.press("Shift+Enter")

    box.press("Enter")
    page.wait_for_timeout(1000)


def send_message_to_group(
    message: str,
    group_name: str = None,
    session_dir: str = ".whatsapp_session",
    headless: bool = False,
    login_timeout_seconds: int = 180,
    action_timeout_seconds: int = 20,
):
    abs_session_dir = os.path.abspath(session_dir)
    os.makedirs(abs_session_dir, exist_ok=True)

    with sync_playwright() as playwright:
        logger.info("Inicializando Playwright Chromium")
        context = playwright.chromium.launch_persistent_context(
            user_data_dir=abs_session_dir,
            headless=headless,
            args=["--disable-notifications"],
            viewport=None,
        )

        try:
            page = context.pages[0] if context.pages else context.new_page()
            page.goto("https://web.whatsapp.com/", wait_until="domcontentloaded", timeout=60000)

            if not headless:
                time.sleep(2)

            logger.info("Aguardando autenticação no WhatsApp Web")
            _wait_for_login(page, timeout_ms=login_timeout_seconds * 1000)

            if group_name:
                logger.info("Abrindo grupo: %s", group_name)
                _open_group_chat(page, group_name=group_name, timeout_ms=action_timeout_seconds * 1000)
            else:
                logger.info("Enviando para conversa atualmente aberta")

            logger.info("Enviando mensagem")
            _send_message(page, message=message, timeout_ms=action_timeout_seconds * 1000)
            logger.info("Mensagem enviada com sucesso")
        finally:
            context.close()
