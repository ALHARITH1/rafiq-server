"""Add the unified publishing page («النشر») on top of the customer-service patched image (assert-guarded, additive)."""
import os
from pathlib import Path

ROOT = Path(os.environ.get('APP_ROOT', '/app')) / 'harith'

# core.py: init schema + job hooks on boot
p = ROOT / 'core.py'; s = p.read_text()
needle = '        register_customer_service(self)'
assert s.count(needle) == 1
p.write_text(s.replace(needle, needle + '\n        from .publishing import register as register_publishing\n        register_publishing(self)'))

# web.py: routes, static version list, export/wipe lists
p = ROOT / 'web.py'; s = p.read_text()
needle = '    routes[0:0] = customer_service_routes(app, R, HTTPError, STATIC)\n'
assert s.count(needle) == 1
s = s.replace(needle, needle + '    from .publishing import routes as publishing_routes\n    routes[0:0] = publishing_routes(app, R, HTTPError, STATIC)\n')
assert s.count('"customer-chat.js")') == 2
s = s.replace('"customer-chat.js")', '"customer-chat.js", "publishing.js")')
needle = '"cs_messages", "cs_answers", "cs_reports"):'
assert s.count(needle) == 2
s = s.replace(needle, '"cs_messages", "cs_answers", "cs_reports", "pub_results", "pub_posts", "pub_media"):')
# OAuth callback of Gmail linking must not intercept the YouTube state (separate callback route is used)
p.write_text(s)

# index.html: load the view after the base views
p = ROOT / 'static' / 'index.html'; s = p.read_text()
needle = '<script src="/static/pm.js"></script>'
assert s.count(needle) == 1
p.write_text(s.replace(needle, needle + '\n<script src="/static/publishing.js"></script>'))

# sw.js: cache bump + precache
p = ROOT / 'static' / 'sw.js'; s = p.read_text()
assert "rafiq-shell-v6-temp-password" in s
s = s.replace('rafiq-shell-v6-temp-password', 'rafiq-shell-v7-publishing').replace("'/static/pm.js',", "'/static/pm.js', '/static/publishing.js',")
p.write_text(s)
print('publishing integration applied')
