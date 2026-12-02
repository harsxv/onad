from __future__ import annotations

import asyncio
import html
import ipaddress
import random
import re
import string
import logging
from typing import Optional

from telegram import InlineKeyboardButton, InlineKeyboardMarkup, Update
from telegram.constants import ChatAction, ParseMode
from telegram.error import BadRequest
from telegram.ext import (
    CallbackQueryHandler,
    CommandHandler,
    ContextTypes,
    ConversationHandler,
    MessageHandler,
    filters,
)

from config import SSH_KEY_PATH, SSH_TIMEOUT, SSH_USER, get_allowed_users
from one_client import format_size, one

logger = logging.getLogger(__name__)

MAX_ERR_LEN = 200


def _safe_error(e: Exception) -> str:
    """Return a user-safe error string, stripping paths and credentials."""
    msg = str(e)[:MAX_ERR_LEN]
    msg = re.sub(r"(/[\w./\-]+)", "[path]", msg)
    msg = re.sub(r"\b\d{1,3}(?:\.\d{1,3}){3}\b", "[ip]", msg)
    return msg

# ── Conversation states ────────────────────────────────────────
(
    SELECT_TEMPLATE,
    DEPLOY_MODE,
    VM_NAME,
    CPU_INPUT,
    RAM_INPUT,
    DISK_INPUT,
    PASSWORD_INPUT,
    COUNT_INPUT,
    CONFIRM,
) = range(9)

# ── UI constants ──────────────────────────────────────────────
HDR = "⬢"
SEP = "━" * 26
SEP_THIN = "─" * 26
ARROW = "▸"
BULLET = "◆"


def _header(title: str) -> str:
    return f"{HDR} <b>{title}</b>\n{SEP}"


def _subheader(title: str) -> str:
    return f"\n{ARROW} <b>{title}</b>"


def _kv(key: str, value: str, icon: str = "") -> str:
    prefix = f"{icon} " if icon else "  "
    return f"{prefix}{key}  <code>{value}</code>"


# ── Auth helper ────────────────────────────────────────────────

async def _check_auth(update: Update) -> bool:
    allowed = get_allowed_users()
    # Deny by default: an empty allowlist means nobody is authorized.
    user = update.effective_user
    if allowed and user is not None and user.id in allowed:
        return True
    if update.callback_query:
        await update.callback_query.answer("⛔ Unauthorized", show_alert=True)
    else:
        await update.effective_message.reply_text("⛔ Akses ditolak.")
    return False


def _rand_suffix(length: int = 4) -> str:
    return "".join(random.choices(string.ascii_lowercase + string.digits, k=length))


def _sanitize_name(name: str) -> str:
    sanitized = "".join(c if c.isalnum() or c in "-_." else "-" for c in name.lower())
    return sanitized[:63]


def _validate_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
        return not addr.is_loopback and not addr.is_link_local
    except ValueError:
        return False


def _escape_one_value(value: str) -> str:
    """Escape a value for OpenNebula template syntax."""
    return value.replace("\\", "\\\\").replace('"', '\\"')


def _build_extra_template(cfg: dict) -> str:
    lines: list[str] = []
    if cfg.get("cpu"):
        cpu = str(int(cfg["cpu"]))
        lines.append(f'CPU = "{cpu}"')
        lines.append(f'VCPU = "{cpu}"')
    if cfg.get("ram"):
        ram = str(int(cfg["ram"]))
        lines.append(f'MEMORY = "{ram}"')
    if cfg.get("disk"):
        disk = str(int(cfg["disk"]))
        lines.append(f'DISK = [ SIZE = "{disk}" ]')
    if cfg.get("password"):
        pw = _escape_one_value(cfg["password"])
        lines.append(f'CONTEXT = [ PASSWORD = "{pw}" ]')
    return "\n".join(lines)


async def _send(update: Update, text: str, kb=None, edit: Optional[bool] = None):
    """Send or edit a message depending on context."""
    should_edit = edit if edit is not None else bool(update.callback_query)
    target = update.callback_query.message if update.callback_query else update.effective_message
    if should_edit:
        await target.edit_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    else:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  /start & /help
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

async def cmd_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    user = update.effective_user
    text = (
        f"{_header('OPENNEBULA VM MANAGER')}\n\n"
        f"Halo, <b>{html.escape(user.first_name)}</b>.\n"
        "Kelola VM OpenNebula langsung dari Telegram.\n\n"
        f"Ketik /help untuk daftar perintah."
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{BULLET} Templates", callback_data="help:templates"),
            InlineKeyboardButton(f"{BULLET} Deploy VM", callback_data="help:deploy"),
        ],
        [
            InlineKeyboardButton(f"{BULLET} My VMs", callback_data="help:vms"),
            InlineKeyboardButton(f"{BULLET} Help", callback_data="help:show"),
        ],
    ])
    await update.message.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def cmd_help(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    await _send_help(update.message, edit=False)


async def _send_help(target, edit: bool = False):
    text = (
        f"{_header('HELP')}\n"
        f"{_subheader('Template & Deploy')}\n"
        "  /templates — Daftar template VM\n"
        "  /deploy — Buat VM baru\n"
        f"{_subheader('VM Management')}\n"
        "  /vms — Daftar semua VM\n"
        "  /vminfo <code>&lt;id&gt;</code> — Detail VM\n"
        f"{_subheader('Health Check & SSH')}\n"
        "  /ping <code>&lt;id&gt;</code> — Cek konektivitas VM\n"
        "  /exec <code>&lt;id&gt;</code> <code>&lt;cmd&gt;</code> — Jalankan command via SSH\n"
        f"{_subheader('Actions')} <i>(dari menu /vms)</i>\n"
        "  ▶ Start · 🔄 Reboot · ⏹ Power Off\n"
        f"{_subheader('Lainnya')}\n"
        "  /cancel — Batalkan operasi\n"
        "  /help — Tampilkan menu ini\n\n"
        f"{SEP_THIN}\n"
        "💡 Password saat deploy otomatis tersimpan untuk /exec\n"
        "💡 Klik 🏥 Ping di detail VM untuk cek konektivitas"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton(f"{BULLET} Templates", callback_data="help:templates"),
            InlineKeyboardButton(f"{BULLET} Deploy VM", callback_data="help:deploy"),
        ],
        [
            InlineKeyboardButton(f"{BULLET} My VMs", callback_data="help:vms"),
        ],
    ])
    if edit:
        await target.edit_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    else:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  /templates
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

def _format_template_list(templates: list[dict]) -> str:
    lines = [f"{_header('TEMPLATES')}\n"]
    for t in templates:
        specs = f"{t['vcpu']} vCPU · {format_size(t['memory'], compact=True)} · {format_size(t['disk_size'], compact=True)}"
        lines.append(
            f"{BULLET} <b>{html.escape(t['name'])}</b>  <code>#{t['id']}</code>\n"
            f"    {specs}\n"
        )
    return "\n".join(lines)


async def cmd_templates(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        templates = await one.template_pool()
    except Exception as e:
        await update.message.reply_text(f"❌ Gagal fetch templates:\n<code>{html.escape(str(e))}</code>", parse_mode=ParseMode.HTML)
        return

    if not templates:
        await update.message.reply_text("Tidak ada template tersedia.")
        return

    text = _format_template_list(templates)

    buttons = []
    for t in templates:
        specs = f"{t['vcpu']}C · {format_size(t['memory'], compact=True)} · {format_size(t['disk_size'], compact=True)}"
        buttons.append([InlineKeyboardButton(
            f"🚀 {t['name']}  [{specs}]",
            callback_data=f"qtmpl:{t['id']}",
        )])

    await update.message.reply_text(
        text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML,
    )


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  DEPLOY CONVERSATION
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

async def deploy_start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return ConversationHandler.END
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        templates = await one.template_pool()
    except Exception as e:
        await update.message.reply_text(f"❌ Error:\n<code>{html.escape(str(e))}</code>", parse_mode=ParseMode.HTML)
        return ConversationHandler.END

    if not templates:
        await update.message.reply_text("Tidak ada template tersedia.")
        return ConversationHandler.END

    buttons = []
    for t in templates:
        specs = f"{t['vcpu']}C · {format_size(t['memory'], compact=True)} · {format_size(t['disk_size'], compact=True)}"
        label = f"{t['name']}  [{specs}]"
        buttons.append([InlineKeyboardButton(label, callback_data=f"tmpl:{t['id']}")])

    text = f"{_header('DEPLOY VM')}\n\nPilih template:"
    await update.message.reply_text(
        text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML,
    )
    return SELECT_TEMPLATE


async def template_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    tid = int(query.data.split(":")[1])

    try:
        tmpl = await one.template_info(tid)
    except Exception as e:
        await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return ConversationHandler.END

    context.user_data["deploy"] = {
        "template_id": tid,
        "template_name": tmpl["name"],
        "default_cpu": tmpl["vcpu"],
        "default_ram": tmpl["memory"],
        "default_disk": tmpl["disk_size"],
        "cpu": None,
        "ram": None,
        "disk": None,
        "password": None,
        "vm_name": None,
        "count": 1,
        "custom": False,
    }

    specs = f"{tmpl['vcpu']} vCPU · {format_size(tmpl['memory'], compact=True)} · {format_size(tmpl['disk_size'], compact=True)}"
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"📦 <b>{html.escape(tmpl['name'])}</b>\n"
        f"    {specs}\n\n"
        "Pilih mode deployment:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ Quick Deploy", callback_data="mode:default"),
            InlineKeyboardButton("⚙ Custom", callback_data="mode:custom"),
        ]
    ])
    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    return DEPLOY_MODE


async def mode_selected(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    mode = query.data.split(":")[1]
    context.user_data["deploy"]["custom"] = mode == "custom"

    step = "1/6" if mode == "custom" else "1/3"
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⏭ Auto-generate", callback_data="name:skip")]])
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[{step}] Nama VM</b>\n\n"
        "Ketik nama VM atau auto-generate:"
    )
    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    return VM_NAME


async def _handle_name(update: Update, context: ContextTypes.DEFAULT_TYPE, name: Optional[str]):
    cfg = context.user_data["deploy"]
    if name:
        cfg["vm_name"] = _sanitize_name(name)
    else:
        cfg["vm_name"] = f"vm-{_sanitize_name(cfg['template_name'])}-{_rand_suffix()}"

    if cfg["custom"]:
        return await _ask_cpu(update, context)
    return await _ask_password(update, context)


async def name_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    return await _handle_name(update, context, update.message.text.strip())


async def name_skipped(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    return await _handle_name(update, context, None)


# ── CPU ────────────────────────────────────────────────────────

async def _ask_cpu(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[2/6] CPU (vCPU)</b>\n"
        f"Default: <code>{cfg['default_cpu']}</code>\n\n"
        "Pilih atau ketik nilai:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1", callback_data="cpu:1"),
            InlineKeyboardButton("2", callback_data="cpu:2"),
            InlineKeyboardButton("4", callback_data="cpu:4"),
            InlineKeyboardButton("8", callback_data="cpu:8"),
        ],
    ])
    await _send(update, text, kb)
    return CPU_INPUT


async def cpu_from_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    context.user_data["deploy"]["cpu"] = update.callback_query.data.split(":")[1]
    return await _ask_ram(update, context)


async def cpu_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    val = update.message.text.strip()
    if not val.isdigit() or int(val) < 1:
        await update.message.reply_text("⚠ Masukkan angka yang valid (min 1).")
        return CPU_INPUT
    context.user_data["deploy"]["cpu"] = val
    return await _ask_ram(update, context)


# ── RAM ────────────────────────────────────────────────────────

async def _ask_ram(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[3/6] RAM</b>\n"
        f"Default: <code>{format_size(cfg['default_ram'])}</code>\n\n"
        "Pilih atau ketik dalam MB:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("512 MB", callback_data="ram:512"),
            InlineKeyboardButton("1 GB", callback_data="ram:1024"),
            InlineKeyboardButton("2 GB", callback_data="ram:2048"),
        ],
        [
            InlineKeyboardButton("4 GB", callback_data="ram:4096"),
            InlineKeyboardButton("8 GB", callback_data="ram:8192"),
            InlineKeyboardButton("16 GB", callback_data="ram:16384"),
        ],
    ])
    await _send(update, text, kb)
    return RAM_INPUT


async def ram_from_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    context.user_data["deploy"]["ram"] = update.callback_query.data.split(":")[1]
    return await _ask_disk(update, context)


async def ram_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    val = update.message.text.strip()
    if not val.isdigit() or int(val) < 128:
        await update.message.reply_text("⚠ Masukkan angka yang valid dalam MB (min 128).")
        return RAM_INPUT
    context.user_data["deploy"]["ram"] = val
    return await _ask_disk(update, context)


# ── Disk ───────────────────────────────────────────────────────

async def _ask_disk(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[4/6] Disk</b>\n"
        f"Default: <code>{format_size(cfg['default_disk'])}</code>\n\n"
        "Pilih, ketik dalam MB, atau pakai default:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("10 GB", callback_data="disk:10240"),
            InlineKeyboardButton("20 GB", callback_data="disk:20480"),
            InlineKeyboardButton("50 GB", callback_data="disk:51200"),
        ],
        [
            InlineKeyboardButton("100 GB", callback_data="disk:102400"),
            InlineKeyboardButton("⏭ Default", callback_data="disk:skip"),
        ],
    ])
    await _send(update, text, kb)
    return DISK_INPUT


async def disk_from_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()
    val = query.data.split(":")[1]
    if val != "skip":
        context.user_data["deploy"]["disk"] = val
    return await _ask_password(update, context)


async def disk_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    val = update.message.text.strip()
    if not val.isdigit() or int(val) < 1024:
        await update.message.reply_text("⚠ Masukkan angka yang valid dalam MB (min 1024).")
        return DISK_INPUT
    context.user_data["deploy"]["disk"] = val
    return await _ask_password(update, context)


# ── Password ───────────────────────────────────────────────────

async def _ask_password(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    step = "5/6" if cfg["custom"] else "2/3"
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[{step}] Password</b>\n\n"
        "Ketik password untuk VM atau skip:"
    )
    kb = InlineKeyboardMarkup([[InlineKeyboardButton("⏭ Skip", callback_data="pwd:skip")]])
    await _send(update, text, kb)
    return PASSWORD_INPUT


async def password_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data["deploy"]["password"] = update.message.text.strip()
    return await _ask_count(update, context)


async def password_skipped(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    return await _ask_count(update, context)


# ── Count ──────────────────────────────────────────────────────

async def _ask_count(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    step = "6/6" if cfg["custom"] else "3/3"
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"<b>[{step}] Jumlah VM</b>\n\n"
        "Berapa VM yang ingin dibuat?"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("1", callback_data="count:1"),
            InlineKeyboardButton("2", callback_data="count:2"),
            InlineKeyboardButton("3", callback_data="count:3"),
        ],
        [
            InlineKeyboardButton("5", callback_data="count:5"),
            InlineKeyboardButton("10", callback_data="count:10"),
        ],
    ])
    await _send(update, text, kb)
    return COUNT_INPUT


async def count_from_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    await update.callback_query.answer()
    context.user_data["deploy"]["count"] = int(update.callback_query.data.split(":")[1])
    return await _show_confirm(update, context)


async def count_from_text(update: Update, context: ContextTypes.DEFAULT_TYPE):
    val = update.message.text.strip()
    if not val.isdigit() or int(val) < 1 or int(val) > 50:
        await update.message.reply_text("⚠ Masukkan angka 1–50.")
        return COUNT_INPUT
    context.user_data["deploy"]["count"] = int(val)
    return await _show_confirm(update, context)


# ── Confirm ────────────────────────────────────────────────────

async def _show_confirm(update: Update, context: ContextTypes.DEFAULT_TYPE):
    cfg = context.user_data["deploy"]
    cpu = cfg["cpu"] or cfg["default_cpu"]
    ram = format_size(cfg["ram"] or cfg["default_ram"])
    disk = format_size(cfg["disk"] or cfg["default_disk"])
    pw = "••••••••" if cfg["password"] else "—"

    text = (
        f"{_header('KONFIRMASI DEPLOY')}\n\n"
        f"{_kv('Template', html.escape(cfg['template_name']), '📦')}\n"
        f"{_kv('Nama', html.escape(cfg['vm_name']), '📝')}\n"
        f"{_kv('CPU', f'{cpu} vCPU', '⚙')}\n"
        f"{_kv('RAM', ram, '💾')}\n"
        f"{_kv('Disk', disk, '💿')}\n"
        f"{_kv('Password', pw, '🔑')}\n"
        f"{_kv('Jumlah', str(cfg['count']), '🔢')}\n\n"
        "Lanjutkan deployment?"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("✅ Deploy", callback_data="deploy:confirm"),
            InlineKeyboardButton("✕ Batal", callback_data="deploy:cancel"),
        ]
    ])
    await _send(update, text, kb)
    return CONFIRM


async def deploy_confirmed(update: Update, context: ContextTypes.DEFAULT_TYPE):
    query = update.callback_query
    await query.answer()

    if query.data.split(":")[1] == "cancel":
        await query.edit_message_text(f"{HDR} Deployment dibatalkan.")
        context.user_data.pop("deploy", None)
        return ConversationHandler.END

    cfg = context.user_data["deploy"]
    extra = _build_extra_template(cfg)
    count = cfg["count"]
    base_name = cfg["vm_name"]

    await query.edit_message_text(f"{HDR} Deploying VM(s)...")

    results: list[dict] = []
    errors: list[str] = []

    for i in range(count):
        name = f"{base_name}-{i + 1}" if count > 1 else base_name
        try:
            vm_id = await one.instantiate(cfg["template_id"], name, extra)
            results.append({"id": vm_id, "name": name})
        except Exception as e:
            errors.append(f"{name}: {e}")

    if cfg.get("password") and results:
        if "vm_passwords" not in context.user_data:
            context.user_data["vm_passwords"] = {}
        for r in results:
            context.user_data["vm_passwords"][str(r["id"])] = cfg["password"]

    lines = [f"{_header('DEPLOY COMPLETE')}\n"]
    for r in results:
        lines.append(f"  ✓ <b>{html.escape(r['name'])}</b>  ·  ID <code>{r['id']}</code>")

    if errors:
        lines.append(f"\n{ARROW} <b>Errors</b>")
        for err in errors:
            lines.append(f"  ✕ {html.escape(err)}")

    lines.append(f"\n{SEP_THIN}")
    lines.append("Klik VM di bawah untuk cek detail & IP:")

    buttons = []
    for r in results:
        buttons.append([InlineKeyboardButton(
            f"🖥 #{r['id']}  {html.escape(r['name'])}",
            callback_data=f"vm:{r['id']}",
        )])
    buttons.append([InlineKeyboardButton("📋 Semua VMs", callback_data="vms:page:0")])

    await query.edit_message_text(
        "\n".join(lines), reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML,
    )
    context.user_data.pop("deploy", None)
    return ConversationHandler.END


async def deploy_cancel(update: Update, context: ContextTypes.DEFAULT_TYPE):
    context.user_data.pop("deploy", None)
    text = f"{HDR} Deployment dibatalkan."
    if update.callback_query:
        await update.callback_query.answer()
        await update.callback_query.edit_message_text(text)
    else:
        await update.message.reply_text(text)
    return ConversationHandler.END


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  VM LIST & ACTIONS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

VM_PAGE_SIZE = 8


async def cmd_vms(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        vms = await one.vm_pool()
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    if not vms:
        await update.message.reply_text(f"{HDR} Tidak ada VM ditemukan.")
        return

    context.user_data["vm_cache"] = vms
    await _send_vm_page(update.message, vms, page=0)


async def _send_vm_page(target, vms: list[dict], page: int, edit: bool = False):
    total = len(vms)
    start = page * VM_PAGE_SIZE
    end = min(start + VM_PAGE_SIZE, total)
    page_vms = vms[start:end]

    running = sum(1 for v in vms if v["state_str"] == "RUNNING")
    text = (
        f"{_header('VM LIST')}\n"
        f"  {running} running · {total} total  ({start + 1}–{end})\n"
    )

    buttons = []
    for v in page_vms:
        label = f"{v['state_emoji']} #{v['id']}  {v['name']}  [{v['state_str']}]"
        buttons.append([InlineKeyboardButton(label, callback_data=f"vm:{v['id']}")])

    nav = []
    if page > 0:
        nav.append(InlineKeyboardButton("◀ Prev", callback_data=f"vms:page:{page - 1}"))
    if end < total:
        nav.append(InlineKeyboardButton("Next ▶", callback_data=f"vms:page:{page + 1}"))
    if nav:
        buttons.append(nav)

    if edit:
        await target.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
    else:
        await target.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)


async def vm_page_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer()
    page = int(query.data.split(":")[2])
    vms = context.user_data.get("vm_cache", [])
    if not vms:
        try:
            vms = await one.vm_pool()
            context.user_data["vm_cache"] = vms
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
            return
    await _send_vm_page(query.message, vms, page, edit=True)


async def vm_selected_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer()
    vid = int(query.data.split(":")[1])

    try:
        vm = await one.vm_info(vid)
    except Exception as e:
        await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    await _show_vm_detail(query.message, vm, edit=True)


async def _show_vm_detail(target, vm: dict, edit: bool = False):
    ip_list = ", ".join(vm["ips"]) if vm["ips"] and vm["ips"][0] != "N/A" else "—"
    vid = vm["id"]

    cpu_str = f"{vm['vcpu']} vCPU"
    text = (
        f"{_header('VM DETAIL')}\n\n"
        f"  <b>{html.escape(vm['name'])}</b>\n"
        f"  {vm['state_emoji']} {vm['state_str']}  ·  ID <code>{vid}</code>\n"
        f"{_subheader('Resources')}\n"
        f"{_kv('CPU', cpu_str, '⚙')}\n"
        f"{_kv('RAM', format_size(vm['memory']), '💾')}\n"
        f"{_kv('Disk', format_size(vm['disk_size']), '💿')}\n"
        f"{_subheader('Network')}\n"
        f"{_kv('IP', ip_list, '🌐')}\n"
    )

    if vm["ip"] and vm["ip"] != "N/A" and vm["state_str"] == "RUNNING":
        text += (
            f"\n{SEP_THIN}\n"
            f"💡 <code>/exec {vid} uptime</code>\n"
            f"💡 <code>/ping {vid}</code>"
        )

    buttons = _action_buttons_for_state(vm)

    util_row = [InlineKeyboardButton("🔄 Refresh", callback_data=f"vmref:{vid}")]
    if vm["ip"] and vm["ip"] != "N/A" and vm["state_str"] == "RUNNING":
        util_row.append(InlineKeyboardButton("🏥 Ping", callback_data=f"ping:{vid}"))
    buttons.append(util_row)
    buttons.append([InlineKeyboardButton("◀ Kembali", callback_data="vms:page:0")])

    if edit:
        await target.edit_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)
    else:
        await target.reply_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)


def _action_buttons_for_state(vm: dict) -> list[list[InlineKeyboardButton]]:
    state = vm["state"]
    state_str = vm["state_str"]
    vid = vm["id"]
    row: list[InlineKeyboardButton] = []

    if state_str == "RUNNING":
        row.append(InlineKeyboardButton("🔄 Reboot", callback_data=f"act:{vid}:reboot"))
        row.append(InlineKeyboardButton("⏹ Power Off", callback_data=f"act:{vid}:poweroff"))
    elif state in (4, 5, 8) or state_str in ("POWEROFF", "STOPPED", "SUSPENDED", "UNDEPLOYED"):
        row.append(InlineKeyboardButton("▶ Start", callback_data=f"act:{vid}:resume"))

    return [row] if row else []


async def vm_action_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    parts = query.data.split(":")
    vid = int(parts[1])
    action = parts[2]

    allowed_actions = {"resume", "reboot", "poweroff"}
    if action not in allowed_actions:
        await query.answer("⛔ Aksi tidak diizinkan", show_alert=True)
        return

    action_labels = {"resume": "▶ Starting", "reboot": "🔄 Rebooting", "poweroff": "⏹ Powering off"}
    await query.answer(f"{action_labels.get(action, action)}...")

    try:
        await one.vm_action(action, vid)
    except Exception as e:
        await query.edit_message_text(
            f"❌ <b>{action}</b> gagal pada VM {vid}:\n<code>{html.escape(str(e))}</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    done_labels = {"resume": "▶ Started", "reboot": "🔄 Rebooted", "poweroff": "⏹ Powered off"}
    await query.edit_message_text(
        f"{HDR} {done_labels.get(action, action)} VM <code>{vid}</code>\n\nMemuat info...",
        parse_mode=ParseMode.HTML,
    )

    try:
        vm = await one.vm_info(vid)
        await _show_vm_detail(query.message, vm, edit=True)
    except BadRequest:
        pass
    except Exception as e:
        logger.warning("Failed to refresh VM %s after action: %s", vid, e)


async def vm_refresh_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer("Refreshing...")
    vid = int(query.data.split(":")[1])
    try:
        vm = await one.vm_info(vid)
        await _show_vm_detail(query.message, vm, edit=True)
    except BadRequest as e:
        if "Message is not modified" not in str(e):
            await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
    except Exception as e:
        await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)


# ── /vminfo <id> ───────────────────────────────────────────────

async def cmd_vminfo(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    if not context.args:
        await update.message.reply_text(
            f"{HDR} Usage: /vminfo <code>&lt;vm_id&gt;</code>", parse_mode=ParseMode.HTML
        )
        return

    try:
        vid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠ VM ID tidak valid.")
        return

    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        vm = await one.vm_info(vid)
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    await _show_vm_detail(update.message, vm, edit=False)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  PING / HEALTH CHECK
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

async def _ping_ip(ip: str, count: int = 3) -> dict:
    if not _validate_ip(ip):
        raise ValueError(f"Invalid IP address: {ip}")
    proc = await asyncio.create_subprocess_exec(
        "ping", "-c", str(count), "-W", "3", ip,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        stdout, _ = await asyncio.wait_for(proc.communicate(), timeout=20)
    except asyncio.TimeoutError:
        proc.kill()
        await proc.wait()
        raise

    output = stdout.decode()
    result = {"reachable": proc.returncode == 0, "output": output, "ip": ip}

    for line in output.splitlines():
        if "min/avg/max" in line:
            try:
                stats = line.split("=")[1].strip().split("/")
                result["min"] = stats[0].strip()
                result["avg"] = stats[1].strip()
                result["max"] = stats[2].strip()
            except (IndexError, ValueError):
                pass
            break

    for line in output.splitlines():
        if "packet loss" in line:
            for part in line.split(","):
                if "packet loss" in part:
                    result["loss"] = part.strip()
                    break
            break

    return result


async def cmd_ping(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    if not context.args:
        await update.message.reply_text(
            f"{HDR} Usage: /ping <code>&lt;vm_id&gt;</code>", parse_mode=ParseMode.HTML
        )
        return

    try:
        vid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠ VM ID tidak valid.")
        return

    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        vm = await one.vm_info(vid)
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    ip = vm["ip"]
    if not ip or ip == "N/A":
        await update.message.reply_text(
            f"⚠ VM <b>{html.escape(vm['name'])}</b> tidak punya IP (state: {vm['state_str']}).",
            parse_mode=ParseMode.HTML,
        )
        return

    await _do_ping(update.message, vm, edit=False)


async def _do_ping(target, vm: dict, edit: bool = False):
    ip = vm["ip"]
    try:
        result = await _ping_ip(ip)
    except asyncio.TimeoutError:
        text = (
            f"{_header('HEALTH CHECK')}\n\n"
            f"  <b>{html.escape(vm['name'])}</b>  ·  <code>{ip}</code>\n\n"
            "  🔴 <b>TIMEOUT</b> — tidak merespons"
        )
        kb = InlineKeyboardMarkup([
            [
                InlineKeyboardButton("🔄 Coba lagi", callback_data=f"ping:{vm['id']}"),
                InlineKeyboardButton("◀ VM Detail", callback_data=f"vm:{vm['id']}"),
            ],
        ])
        if edit:
            await target.edit_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
        else:
            await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
        return

    if result["reachable"]:
        status = "🟢 REACHABLE"
        latency = f"  ⏱  {result.get('min', '?')} / {result.get('avg', '?')} / {result.get('max', '?')} ms"
    else:
        status = "🔴 UNREACHABLE"
        latency = ""

    loss = result.get("loss", "N/A")
    text = (
        f"{_header('HEALTH CHECK')}\n\n"
        f"  <b>{html.escape(vm['name'])}</b>  ·  <code>{ip}</code>\n\n"
        f"  📡  <b>{status}</b>\n"
        f"  📦  {loss}\n"
    )
    if latency:
        text += f"{latency}  <i>(min/avg/max)</i>\n"

    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("🔄 Ping lagi", callback_data=f"ping:{vm['id']}"),
            InlineKeyboardButton("◀ VM Detail", callback_data=f"vm:{vm['id']}"),
        ],
    ])
    if edit:
        await target.edit_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    else:
        await target.reply_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)


async def ping_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer("Pinging...")
    vid = int(query.data.split(":")[1])
    try:
        vm = await one.vm_info(vid)
        await _do_ping(query.message, vm, edit=True)
    except BadRequest as e:
        if "Message is not modified" not in str(e):
            await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
    except Exception as e:
        await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  SSH EXEC
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

MAX_OUTPUT_LEN = 3500


async def _ssh_exec(ip: str, command: str, password: Optional[str] = None) -> dict:
    if not _validate_ip(ip):
        raise ValueError(f"Invalid IP address: {ip}")
    import asyncssh

    connect_kwargs: dict = {
        "host": ip,
        "username": SSH_USER,
        "known_hosts": None,  # SECURITY: disabled for freshly deployed VMs with no prior host keys
        "connect_timeout": SSH_TIMEOUT,
    }

    if SSH_KEY_PATH:
        connect_kwargs["client_keys"] = [SSH_KEY_PATH]
    elif password:
        connect_kwargs["password"] = password
    else:
        connect_kwargs["password"] = ""

    async with asyncssh.connect(**connect_kwargs) as conn:
        result = await asyncio.wait_for(
            conn.run(command, check=False), timeout=SSH_TIMEOUT
        )
        return {
            "stdout": result.stdout or "",
            "stderr": result.stderr or "",
            "exit_code": result.exit_status,
        }


async def cmd_exec(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return

    if not context.args or len(context.args) < 2:
        text = (
            f"{_header('SSH EXEC')}\n\n"
            "Usage: /exec <code>&lt;vm_id&gt;</code> <code>&lt;command&gt;</code>\n\n"
            "Contoh:\n"
            "  <code>/exec 42 uptime</code>\n"
            "  <code>/exec 42 df -h</code>\n"
            "  <code>/exec 42 systemctl status nginx</code>"
        )
        await update.message.reply_text(text, parse_mode=ParseMode.HTML)
        return

    try:
        vid = int(context.args[0])
    except ValueError:
        await update.message.reply_text("⚠ VM ID tidak valid.")
        return

    command = " ".join(context.args[1:])

    await update.message.chat.send_action(ChatAction.TYPING)
    try:
        vm = await one.vm_info(vid)
    except Exception as e:
        await update.message.reply_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    ip = vm["ip"]
    if not ip or ip == "N/A":
        await update.message.reply_text(
            f"⚠ VM <b>{html.escape(vm['name'])}</b> tidak punya IP.",
            parse_mode=ParseMode.HTML,
        )
        return

    if vm["state_str"] != "RUNNING":
        await update.message.reply_text(
            f"⚠ VM <b>{html.escape(vm['name'])}</b> state: {vm['state_str']}. Harus RUNNING.",
            parse_mode=ParseMode.HTML,
        )
        return

    password = context.user_data.get("vm_passwords", {}).get(str(vid))

    try:
        result = await _ssh_exec(ip, command, password)
    except ImportError:
        await update.message.reply_text(
            "❌ <code>asyncssh</code> belum terinstall.\n"
            "Jalankan: <code>pip install asyncssh</code>",
            parse_mode=ParseMode.HTML,
        )
        return
    except asyncio.TimeoutError:
        await update.message.reply_text(
            f"❌ SSH timeout ({SSH_TIMEOUT}s) ke <code>{ip}</code>.",
            parse_mode=ParseMode.HTML,
        )
        return
    except Exception as e:
        logger.error("SSH error to %s: %s", ip, e)
        await update.message.reply_text(
            f"❌ SSH error:\n<code>{html.escape(_safe_error(e))}</code>",
            parse_mode=ParseMode.HTML,
        )
        return

    output = result["stdout"]
    if result["stderr"]:
        output += ("\n" if output else "") + result["stderr"]
    output = output.strip()

    truncated = ""
    if len(output) > MAX_OUTPUT_LEN:
        output = output[:MAX_OUTPUT_LEN]
        truncated = "\n<i>... (output terpotong)</i>"

    exit_icon = "✓" if result["exit_code"] == 0 else "✕"

    text = (
        f"{_header('SSH EXEC')}\n\n"
        f"  <b>{html.escape(vm['name'])}</b>  ·  <code>{ip}</code>\n"
        f"  {exit_icon} exit <code>{result['exit_code']}</code>\n\n"
        f"<code>$ {html.escape(command)}</code>\n\n"
    )
    if output:
        text += f"<pre>{html.escape(output)}</pre>{truncated}"
    else:
        text += "<i>(no output)</i>"

    await update.message.reply_text(text, parse_mode=ParseMode.HTML)


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  HELP SHORTCUT CALLBACKS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

async def help_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer()
    action = query.data.split(":")[1]

    if action == "show":
        await _send_help(query.message, edit=True)

    elif action == "templates":
        try:
            templates = await one.template_pool()
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
            return
        if not templates:
            await query.edit_message_text("Tidak ada template tersedia.")
            return
        text = _format_template_list(templates)
        buttons = []
        for t in templates:
            specs = f"{t['vcpu']}C · {format_size(t['memory'], compact=True)} · {format_size(t['disk_size'], compact=True)}"
            buttons.append([InlineKeyboardButton(
                f"🚀 {t['name']}  [{specs}]",
                callback_data=f"qtmpl:{t['id']}",
            )])
        buttons.append([InlineKeyboardButton("◀ Kembali", callback_data="help:show")])
        await query.edit_message_text(text, reply_markup=InlineKeyboardMarkup(buttons), parse_mode=ParseMode.HTML)

    elif action == "deploy":
        text = (
            f"{_header('DEPLOY VM')}\n\n"
            "Ketik /deploy untuk mulai.\n\n"
            f"{ARROW} <b>Flow</b>\n"
            "  1. Pilih template\n"
            "  2. Quick Deploy atau Custom\n"
            "  3. Nama VM (atau auto-generate)\n"
            "  4. <i>[Custom]</i> CPU, RAM, disk\n"
            "  5. Password (atau skip)\n"
            "  6. Jumlah VM\n"
            "  7. Konfirmasi & deploy\n\n"
            f"{SEP_THIN}\n"
            "Setelah deploy, cek IP: /vminfo <code>&lt;id&gt;</code>"
        )
        kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀ Kembali", callback_data="help:show")]])
        await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)

    elif action == "vms":
        try:
            vms = await one.vm_pool()
            context.user_data["vm_cache"] = vms
        except Exception as e:
            await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
            return
        if not vms:
            kb = InlineKeyboardMarkup([[InlineKeyboardButton("◀ Kembali", callback_data="help:show")]])
            await query.edit_message_text(
                f"{HDR} Belum ada VM. Gunakan /deploy untuk buat VM baru.",
                reply_markup=kb,
            )
            return
        await _send_vm_page(query.message, vms, page=0, edit=True)


# ── Quick deploy from /templates ────────────────────────────────

async def quick_template_callback(update: Update, context: ContextTypes.DEFAULT_TYPE):
    """When user clicks a template from /templates, jump into deploy flow."""
    if not await _check_auth(update):
        return
    query = update.callback_query
    await query.answer()
    tid = int(query.data.split(":")[1])

    try:
        tmpl = await one.template_info(tid)
    except Exception as e:
        await query.edit_message_text(f"❌ Error: {html.escape(str(e))}", parse_mode=ParseMode.HTML)
        return

    context.user_data["deploy"] = {
        "template_id": tid,
        "template_name": tmpl["name"],
        "default_cpu": tmpl["vcpu"],
        "default_ram": tmpl["memory"],
        "default_disk": tmpl["disk_size"],
        "cpu": None,
        "ram": None,
        "disk": None,
        "password": None,
        "vm_name": None,
        "count": 1,
        "custom": False,
    }

    specs = f"{tmpl['vcpu']} vCPU · {format_size(tmpl['memory'], compact=True)} · {format_size(tmpl['disk_size'], compact=True)}"
    text = (
        f"{_header('DEPLOY VM')}\n\n"
        f"📦 <b>{html.escape(tmpl['name'])}</b>\n"
        f"    {specs}\n\n"
        "Pilih mode deployment:"
    )
    kb = InlineKeyboardMarkup([
        [
            InlineKeyboardButton("⚡ Quick Deploy", callback_data="mode:default"),
            InlineKeyboardButton("⚙ Custom", callback_data="mode:custom"),
        ]
    ])
    await query.edit_message_text(text, reply_markup=kb, parse_mode=ParseMode.HTML)
    return DEPLOY_MODE


# ── Error handler ──────────────────────────────────────────────

async def error_handler(update: Update, context: ContextTypes.DEFAULT_TYPE):
    if isinstance(context.error, BadRequest) and "Message is not modified" in str(context.error):
        return
    logger.error("Exception while handling update %s:", update, exc_info=context.error)
    if update and update.effective_message:
        await update.effective_message.reply_text("⚠ Terjadi error. Coba lagi.")


# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━
#  REGISTER ALL HANDLERS
# ━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━━

deploy_conversation = ConversationHandler(
    entry_points=[
        CommandHandler("deploy", deploy_start),
        CallbackQueryHandler(quick_template_callback, pattern=r"^qtmpl:"),
    ],
    per_message=False,
    states={
        SELECT_TEMPLATE: [CallbackQueryHandler(template_selected, pattern=r"^tmpl:")],
        DEPLOY_MODE: [CallbackQueryHandler(mode_selected, pattern=r"^mode:")],
        VM_NAME: [
            CallbackQueryHandler(name_skipped, pattern=r"^name:skip$"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, name_from_text),
        ],
        CPU_INPUT: [
            CallbackQueryHandler(cpu_from_callback, pattern=r"^cpu:"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, cpu_from_text),
        ],
        RAM_INPUT: [
            CallbackQueryHandler(ram_from_callback, pattern=r"^ram:"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, ram_from_text),
        ],
        DISK_INPUT: [
            CallbackQueryHandler(disk_from_callback, pattern=r"^disk:"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, disk_from_text),
        ],
        PASSWORD_INPUT: [
            CallbackQueryHandler(password_skipped, pattern=r"^pwd:skip$"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, password_from_text),
        ],
        COUNT_INPUT: [
            CallbackQueryHandler(count_from_callback, pattern=r"^count:"),
            MessageHandler(filters.TEXT & ~filters.COMMAND, count_from_text),
        ],
        CONFIRM: [CallbackQueryHandler(deploy_confirmed, pattern=r"^deploy:")],
    },
    fallbacks=[
        CommandHandler("cancel", deploy_cancel),
        CallbackQueryHandler(deploy_cancel, pattern=r"^deploy:cancel$"),
    ],
)


def register_handlers(app):
    app.add_handler(CommandHandler("start", cmd_start))
    app.add_handler(CommandHandler("help", cmd_help))
    app.add_handler(CommandHandler("templates", cmd_templates))
    app.add_handler(deploy_conversation)
    app.add_handler(CommandHandler("vms", cmd_vms))
    app.add_handler(CommandHandler("vminfo", cmd_vminfo))
    app.add_handler(CommandHandler("ping", cmd_ping))
    app.add_handler(CommandHandler("exec", cmd_exec))
    app.add_handler(CallbackQueryHandler(vm_page_callback, pattern=r"^vms:page:"))
    app.add_handler(CallbackQueryHandler(vm_selected_callback, pattern=r"^vm:\d+$"))
    app.add_handler(CallbackQueryHandler(vm_action_callback, pattern=r"^act:"))
    app.add_handler(CallbackQueryHandler(vm_refresh_callback, pattern=r"^vmref:"))
    app.add_handler(CallbackQueryHandler(ping_callback, pattern=r"^ping:"))
    app.add_handler(CallbackQueryHandler(help_callback, pattern=r"^help:"))
    app.add_error_handler(error_handler)
