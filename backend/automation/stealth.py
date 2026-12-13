# stealth.py — Inject anti-detection JavaScript and DOM cleanup into browser pages
"""
Two-part injection for Playwright browser sessions:
1. Stealth: Patches navigator.webdriver, chrome.runtime, and other bot fingerprint leaks.
2. DOM Cleanup: Marks non-essential DOM elements with data-browser-use-exclude="true"
   so browser-use's serializer skips them, drastically reducing context token usage.
"""

STEALTH_BODY = """
    try {
        Object.defineProperty(navigator, 'webdriver', { get: () => undefined });
        Object.defineProperty(navigator, 'plugins', {
            get: () => [
                { name: 'Chrome PDF Plugin', filename: 'internal-pdf-viewer' },
                { name: 'Chrome PDF Viewer', filename: 'mhjfbmdgcfjbbpaeojofohoefgiehjai' },
                { name: 'Native Client', filename: 'internal-nacl-plugin' }
            ]
        });
        Object.defineProperty(navigator, 'languages', { get: () => ['en-US', 'en'] });
        if (!window.chrome) { window.chrome = {}; }
        if (!window.chrome.runtime) {
            window.chrome.runtime = { connect: () => {}, sendMessage: () => {} };
        }
        const originalQuery = window.navigator.permissions.query;
        window.navigator.permissions.query = (p) => (
            p.name === 'notifications' ? Promise.resolve({ state: Notification.permission }) : originalQuery(p)
        );
        Object.defineProperty(navigator, 'hardwareConcurrency', { get: () => 8 });
        Object.defineProperty(navigator, 'deviceMemory', { get: () => 8 });
        // Mask WebGL renderer
        const getParameter = WebGLRenderingContext.prototype.getParameter;
        WebGLRenderingContext.prototype.getParameter = function(parameter) {
            if (parameter === 37445) return 'Intel Open Source Technology Center';
            if (parameter === 37446) return 'Mesa DRI Intel(R) UHD Graphics (CML GT2)';
            return getParameter.apply(this, arguments);
        };
    } catch(e) {}
"""

STEALTH_JS = f"(function() {{{STEALTH_BODY}}})();"
STEALTH_EVAL_JS = f"() => {{{STEALTH_BODY}}}"

DOM_CLEANUP_JS = """() => {
    const attr = 'data-browser-use-exclude';
    const tags = ['noscript', 'svg', 'path', 'style', 'script', 'map'];
    tags.forEach(t => {
        document.querySelectorAll(t).forEach(el => el.setAttribute(attr, 'true'));
    });

    const items = [
        '[id*="google_ads"]', 'iframe', '[class*="cookie"]', '[class*="modal-dialog"]',
        '[class*="overlay"]', '[style*="display: none"]', '[hidden]'
    ];
    items.forEach(s => {
        try {
            document.querySelectorAll(s).forEach(el => el.setAttribute(attr, 'true'));
        } catch(e) {}
    });

    return document.querySelectorAll('[' + attr + '="true"]').length;
}"""

async def inject_stealth(browser_session):
    """Register stealth patches via CDP for future navigations and apply to the current page."""
    try:
        # Prefer CDP Page.addScriptToEvaluateOnNewDocument so patches persist across navigations
        cdp_registered = False
        try:
            get_cdp = getattr(browser_session, "get_or_create_cdp_session", None)
            if callable(get_cdp):
                cdp_session = await get_cdp()
                cdp_client = getattr(cdp_session, "cdp_client", None) or getattr(browser_session, "cdp_client", None)
                session_id = getattr(cdp_session, "session_id", None)
                if cdp_client and hasattr(cdp_client, "send") and hasattr(cdp_client.send, "Page"):
                    await cdp_client.send.Page.addScriptToEvaluateOnNewDocument(
                        params={"source": STEALTH_JS},
                        session_id=session_id,
                    )
                    cdp_registered = True
        except Exception:
            pass

        page = await browser_session.get_current_page()
        if page:
            await page.evaluate(STEALTH_EVAL_JS)
        return cdp_registered
    except Exception:
        return False

async def cleanup_dom(browser_session):
    try:
        page = await browser_session.get_current_page()
        if not page:
            return 0
        count = await page.evaluate(DOM_CLEANUP_JS)
        return count
    except Exception:
        # Don't log syntax errors to console, just fail silently as it's non-critical
        return 0

STALL_BANNER_JS = """(msg) => {
    var old = document.getElementById('__agent_stall_banner');
    if (old) old.remove();

    var banner = document.createElement('div');
    banner.id = '__agent_stall_banner';
    banner.setAttribute('role', 'alert');
    banner.setAttribute('aria-label', msg);
    banner.textContent = msg;
    banner.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:999999;background:#ff0000;color:#fff;padding:16px;font-size:18px;font-weight:bold;text-align:center;';
    document.body.prepend(banner);
}"""

REMOVE_STALL_BANNER_JS = """() => {
    var el = document.getElementById('__agent_stall_banner');
    if (el) el.remove();
}"""

async def inject_stall_banner(browser_session, message: str):
    """Inject a highly visible banner into the page DOM that the agent will see."""
    try:
        page = await browser_session.get_current_page()
        if not page:
            return
        await page.evaluate(STALL_BANNER_JS, message)
    except Exception:
        pass

async def remove_stall_banner(browser_session):
    """Remove the stall banner from the page DOM."""
    try:
        page = await browser_session.get_current_page()
        if not page:
            return
        await page.evaluate(REMOVE_STALL_BANNER_JS)
    except Exception:
        pass

PLAN_BANNER_JS = """(stepNum, stepText, totalSteps) => {
    var old = document.getElementById('__agent_plan_banner');
    if (old) old.remove();
    var banner = document.createElement('div');
    banner.id = '__agent_plan_banner';
    banner.setAttribute('role', 'note');
    banner.setAttribute('aria-label', 'PLAN STEP ' + stepNum + ' of ' + totalSteps + ': ' + stepText);
    banner.textContent = '\u25b6 PLAN STEP ' + stepNum + '/' + totalSteps + ': ' + stepText;
    banner.style.cssText = 'position:fixed;bottom:0;left:0;right:0;z-index:999998;background:#1a6b1a;color:#fff;padding:10px 16px;font-size:15px;font-weight:bold;text-align:left;';
    document.body.appendChild(banner);
}"""

async def inject_plan_banner(browser_session, step_num: int, step_text: str, total_steps: int):
    """Inject a persistent plan-step banner into the page DOM visible to the agent."""
    try:
        page = await browser_session.get_current_page()
        if not page:
            return
        await page.evaluate(PLAN_BANNER_JS, step_num, step_text, total_steps)
    except Exception:
        pass
