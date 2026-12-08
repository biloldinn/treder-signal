import asyncio
import html
import logging
from aiogram import Bot, Dispatcher, F, Router
from aiogram.enums import ParseMode, ChatMemberStatus, ChatType
from aiogram.filters import Command, ChatMemberUpdatedFilter, JOIN_TRANSITION
from aiogram.types import (
    Message, CallbackQuery, ChatMemberUpdated,
    InlineKeyboardMarkup, InlineKeyboardButton, ChatJoinRequest
)

import db

SUPER_ADMINS = [6762465157, 6270526358]
log = logging.getLogger("vip_bot")

def is_super(uid): return uid in SUPER_ADMINS

def main_menu(uid):
    btns = [
        [InlineKeyboardButton(text="📡 Mening kanallarim", callback_data="my_channels")],
        [InlineKeyboardButton(text="📢 Reklama sozlash", callback_data="setup_ad")],
        [InlineKeyboardButton(text="📊 Statistika", callback_data="my_stats")],
    ]
    if is_super(uid):
        btns.append([InlineKeyboardButton(text="👑 Super admin", callback_data="super_panel")])
    return InlineKeyboardMarkup(inline_keyboard=btns)

def back_kb():
    return InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🔙 Orqaga", callback_data="back")]])

router = Router()

@router.message(Command("start"))
async def cmd_start(msg: Message):
    await db.db_add_user(msg.from_user.id, msg.from_user.username, msg.from_user.full_name)
    await db.db_clear_state(msg.from_user.id)
    
    safe_name = html.escape(msg.from_user.full_name or "")
    if is_super(msg.from_user.id):
        await msg.answer(
            f"👋 Salom, <b>{safe_name}</b>!\n\n"
            f"📌 <b>Yangi tartib bo'yicha qanday ishlaydi:</b>\n"
            f"1️⃣ Botni kanalga <b>admin</b> qiling\n"
            f"2️⃣ Kanal sozlamasidan qo'shilishni <b>'Zayavka orqali'</b> qilib qo'ying\n"
            f"3️⃣ <b>📢 Reklama sozlash</b> orqali reklamangizni qo'shing\n"
            f"4️⃣ Kimdir zayavka tashlaganda bot (yoki o'zingiz) qabul qilgach, foydalanuvchiga reklama tashlanadi!\n\n"
            f"🆔 ID: <code>{msg.from_user.id}</code>",
            reply_markup=main_menu(msg.from_user.id)
        )
    else:
        await msg.answer(f"👋 Assalomu alaykum, <b>{safe_name}</b>!\n\nKanalimizga qo'shilish uchun zayavka tashlaganingizda, biz sizga sovg'a (reklama) yuboramiz. Botni bloklamang!")

@router.message(Command("id"))
async def cmd_id(msg: Message):
    await msg.answer(f"🆔 ID: <code>{msg.from_user.id}</code>\n💬 Chat: <code>{msg.chat.id}</code>")

@router.my_chat_member()
async def on_my_chat_member(event: ChatMemberUpdated, bot: Bot):
    chat = event.chat
    if chat.type not in (ChatType.CHANNEL, ChatType.GROUP, ChatType.SUPERGROUP): return
    new = event.new_chat_member.status
    old = event.old_chat_member.status
    if new in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.MEMBER):
        owner = event.from_user.id if event.from_user else 0
        await db.db_add_channel(chat.id, chat.title or str(chat.id), owner)
        try:
            await bot.send_message(owner,
                f"✅ Bot <b>{chat.title}</b> kanaliga qo'shildi!\n\n"
                f"Endi <b>📢 Reklama sozlash</b> tugmasini bosing!",
                reply_markup=main_menu(owner))
        except Exception: pass
    elif old in (ChatMemberStatus.ADMINISTRATOR, ChatMemberStatus.MEMBER) and new in (ChatMemberStatus.LEFT, ChatMemberStatus.KICKED):
        await db.db_del_channel(chat.id)
        await db.db_delete_ad(chat.id)

async def send_ad(bot: Bot, user, chat):
    await db.db_add_user(user.id, user.username, user.full_name)
    ad = await db.db_get_ad(chat.id)
    if not ad or not ad["is_active"]: return
    
    # Faqat oxirgi 1 daqiqa ichida jo'natilmagan bo'lsa jo'natamiz (ikkita ketib qolishini oldini olish uchun)
    already_sent = await db.fetchval(
        "SELECT 1 FROM stats WHERE user_id=$1 AND channel_id=$2 AND CAST(created_at AS timestamp) > NOW() - INTERVAL '1 minute'", 
        user.id, chat.id
    )
    if already_sent: return

    safe_name = html.escape(user.full_name or "Foydalanuvchi")
    safe_title = html.escape(chat.title or str(chat.id))
    mention = f'<a href="tg://user?id={user.id}">{safe_name}</a>'
    txt = ad["text"].replace("{name}", mention).replace("{channel}", f"<b>{safe_title}</b>")
    btn_text = ad["button_text"] or "🎁 Bonusni olish"
    caption = f"🎉 {mention}, tabriklaymiz!\n\n{txt}"
    
    keyboard = [[InlineKeyboardButton(text=btn_text, url=ad["link"])]]
    if ad.get("button2_text") and ad.get("link2"):
        keyboard.append([InlineKeyboardButton(text=ad["button2_text"], url=ad["link2"])])
    kb = InlineKeyboardMarkup(inline_keyboard=keyboard)

    # Faqat lichkaga yuborish (Kanalga tashlamaydi)
    try:
        if ad["photo_id"]:
            await bot.send_photo(user.id, ad["photo_id"], caption=caption, parse_mode=ParseMode.HTML, reply_markup=kb)
        else:
            await bot.send_message(user.id, caption, reply_markup=kb, disable_web_page_preview=False)
        await db.db_log_stat(user.id, chat.id, "message_sent")
    except Exception: pass



@router.chat_join_request()
async def on_join_request(update: ChatJoinRequest, bot: Bot):
    ch = await db.db_get_channel(update.chat.id)
    # Avval reklamani tashlaymiz (zayavka tushgan zahoti!)
    await send_ad(bot, update.from_user, update.chat)
    
    # Keyin agar avto-qabul yoqilgan bo'lsa, qabul qilamiz
    if ch and ch.get("auto_approve"):
        try: await update.approve()
        except Exception: pass

@router.chat_member(ChatMemberUpdatedFilter(JOIN_TRANSITION))
async def on_user_join(event: ChatMemberUpdated, bot: Bot):
    if event.new_chat_member.user.is_bot: return
    await send_ad(bot, event.new_chat_member.user, event.chat)

@router.callback_query(F.data == "back")
async def cb_back(cb: CallbackQuery):
    await db.db_clear_state(cb.from_user.id)
    await cb.message.edit_text("🏠 <b>Bosh menyu</b>", reply_markup=main_menu(cb.from_user.id))
    await cb.answer()

@router.callback_query(F.data == "my_channels")
async def cb_my_channels(cb: CallbackQuery):
    chs = await db.db_get_channels_by_owner(cb.from_user.id)
    if not chs:
        await cb.message.edit_text("📡 <b>Sizda hali kanallar yo'q.</b>", reply_markup=back_kb())
        return await cb.answer()
    text = "📡 <b>Sizning kanallaringiz:</b>\n\n"
    for ch in chs:
        ad = await db.db_get_ad(ch["channel_id"])
        st = "✅ Faol" if (ad and ad["is_active"]) else ("⛔ O'chirilgan" if ad else "⚠️ Sozlanmagan")
        sent = await db.db_stats_by_channel(ch["channel_id"])
        text += f"• <b>{ch['title']}</b>\n  🆔 <code>{ch['channel_id']}</code>\n  {st} | 📨 {sent} ta\n\n"
    await cb.message.edit_text(text, reply_markup=back_kb())
    await cb.answer()

@router.callback_query(F.data == "setup_ad")
async def cb_setup_ad(cb: CallbackQuery):
    chs = await db.db_get_channels_by_owner(cb.from_user.id)
    if not chs:
        await cb.message.edit_text("⚠️ <b>Avval botni kanalga admin qiling!</b>", reply_markup=back_kb())
        return await cb.answer()
    rows = []
    for ch in chs:
        ad = await db.db_get_ad(ch["channel_id"])
        icon = "✅" if (ad and ad["is_active"]) else ("⛔" if ad else "⚠️")
        rows.append([InlineKeyboardButton(text=f"{icon} {ch['title'][:35]}", callback_data=f"manage_{ch['channel_id']}")])
    rows.append([InlineKeyboardButton(text="🔙 Orqaga", callback_data="back")])
    await cb.message.edit_text("📢 <b>Qaysi kanalni boshqarmoqchisiz?</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=rows))
    await cb.answer()

async def channel_manage_kb(ch_id):
    ad = await db.db_get_ad(ch_id)
    ch = await db.db_get_channel(ch_id)
    rows = []
    
    # Har doim chiqadigan tugma
    auto_text = "⛔ Zayavkani O'CHIRISH (Qo'lda)" if ch.get("auto_approve") else "✅ Zayavkani AVTO-QABUL QILISH"
    rows.append([InlineKeyboardButton(text=auto_text, callback_data=f"toggleauto_{ch_id}")])

    if ad:
        toggle_text = "⛔ Reklamani O'CHIRISH (OFF)" if ad["is_active"] else "✅ Reklamani YOQISH (ON)"
        rows.append([InlineKeyboardButton(text=toggle_text, callback_data=f"toggle_{ch_id}")])
        rows.append([InlineKeyboardButton(text="👁 Reklamani ko'rish (Preview)", callback_data=f"preview_{ch_id}")])
        rows.append([InlineKeyboardButton(text="✏️ Tahrirlash (qayta sozlash)", callback_data=f"edit_{ch_id}")])
        rows.append([InlineKeyboardButton(text="🗑 Reklamani o'chirish", callback_data=f"deladq_{ch_id}")])
    else:
        rows.append([InlineKeyboardButton(text="➕ Yangi reklama yaratish", callback_data=f"edit_{ch_id}")])
    
    rows.append([InlineKeyboardButton(text="🔙 Orqaga", callback_data="setup_ad")])
    return InlineKeyboardMarkup(inline_keyboard=rows)

@router.callback_query(F.data.startswith("manage_"))
async def cb_manage_channel(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    ch = await db.db_get_channel(ch_id)
    if not ch: return await cb.answer("Kanal topilmadi", show_alert=True)
    if ch["owner_id"] != cb.from_user.id and not is_super(cb.from_user.id): return await cb.answer("Ruxsat yoq", show_alert=True)

    ad = await db.db_get_ad(ch_id)
    auto_appr = "✅ <b>Yoqilgan (Bot qabul qiladi)</b>" if ch.get("auto_approve") else "⛔ <b>O'chirilgan (Qo'lda)</b>"
    
    if ad:
        status = "✅ <b>Faol</b>" if ad["is_active"] else "⛔ <b>O'chirilgan</b>"
        has_photo = "🖼 Rasm bor" if ad["photo_id"] else "📝 Rasmsiz"
        sent = await db.db_stats_by_channel(ch_id)
        safe_title = html.escape(ch['title'] or str(ch_id))
        safe_preview = html.escape((ad['text'] or '')[:120])
        safe_btn = html.escape(ad['button_text'] or '')
        text = (
            f"📡 <b>{safe_title}</b>\n"
            f"🤖 Avto-qabul: {auto_appr}\n"
            f"📋 <b>Reklama:</b>\n"
            f"📌 {status} | {has_photo}\n"
            f"📝 <i>{safe_preview}...</i>\n"
            f"🔘 Tugma: <b>{safe_btn}</b>\n"
            f"📨 Yuborilgan: {sent} ta"
        )
    else:
        safe_title = html.escape(ch['title'] or str(ch_id))
        text = f"📡 <b>{safe_title}</b>\n🤖 Avto-qabul: {auto_appr}\n\n⚠️ <i>Reklama hali sozlanmagan.</i>"

    await cb.message.edit_text(text, reply_markup=await channel_manage_kb(ch_id))
    await cb.answer()

@router.callback_query(F.data.startswith("toggle_"))
async def cb_toggle(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    ad = await db.db_get_ad(ch_id)
    if not ad: return await cb.answer("Reklama topilmadi", show_alert=True)
    await db.db_toggle_ad(ch_id, not ad["is_active"])
    await cb.answer("Holat o'zgardi!", show_alert=True)
    cb.data = f"manage_{ch_id}"
    await cb_manage_channel(cb)

@router.callback_query(F.data.startswith("toggleauto_"))
async def cb_toggleauto(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    ch = await db.db_get_channel(ch_id)
    if not ch: return await cb.answer("Kanal topilmadi", show_alert=True)
    await db.db_toggle_auto_approve(ch_id, not ch.get("auto_approve"))
    await cb.answer("Avto-qabul qilish o'zgardi!", show_alert=True)
    cb.data = f"manage_{ch_id}"
    await cb_manage_channel(cb)

@router.callback_query(F.data.startswith("preview_"))
async def cb_preview(cb: CallbackQuery, bot: Bot):
    ch_id = int(cb.data.split("_", 1)[1])
    ad = await db.db_get_ad(ch_id)
    ch = await db.db_get_channel(ch_id)
    if not ad: return await cb.answer("Xato", show_alert=True)
    
    safe_name = html.escape(cb.from_user.full_name or "Foydalanuvchi")
    safe_title = html.escape(ch['title'] or str(ch_id))
    mention = f'<a href="tg://user?id={cb.from_user.id}">{safe_name}</a>'
    txt = ad["text"].replace("{name}", mention).replace("{channel}", f"<b>{safe_title}</b>")
    caption = f"🎉 {mention}, tabriklaymiz!\n\n{txt}"
    
    keyboard = [[InlineKeyboardButton(text=ad["button_text"], url=ad["link"])]]
    if ad.get("button2_text") and ad.get("link2"):
        keyboard.append([InlineKeyboardButton(text=ad["button2_text"], url=ad["link2"])])
    kb = InlineKeyboardMarkup(inline_keyboard=keyboard)

    await cb.answer()
    if ad["photo_id"]: await bot.send_photo(cb.from_user.id, ad["photo_id"], caption=caption, parse_mode=ParseMode.HTML, reply_markup=kb)
    else: await bot.send_message(cb.from_user.id, caption, reply_markup=kb)

@router.callback_query(F.data.startswith("deladq_"))
async def cb_delete_confirm(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Ha", callback_data=f"delyes_{ch_id}"), InlineKeyboardButton(text="❌ Yo'q", callback_data=f"manage_{ch_id}")]])
    await cb.message.edit_text("O'chirishni tasdiqlaysizmi?", reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data.startswith("delyes_"))
async def cb_delete_yes(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    await db.db_delete_ad(ch_id)
    await cb.answer("O'chirildi!", show_alert=True)
    cb.data = f"manage_{ch_id}"
    await cb_manage_channel(cb)

@router.callback_query(F.data.startswith("edit_"))
async def cb_edit_ad(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    await db.db_clear_state(cb.from_user.id)
    await db.db_set_state(cb.from_user.id, "wait_photo_text", ch_id)
    await cb.message.edit_text("1️⃣ Rasm va matn yuboring (caption)", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"manage_{ch_id}")]]))
    await cb.answer()

@router.callback_query(F.data == "my_stats")
async def cb_my_stats(cb: CallbackQuery):
    chs = await db.db_get_channels_by_owner(cb.from_user.id)
    if not chs: return await cb.message.edit_text("📊 <i>Kanallar yoq.</i>", reply_markup=back_kb())
    text = "📊 <b>Statistika</b>\n\n"
    total = 0
    for ch in chs:
        s = await db.db_stats_by_channel(ch["channel_id"]); total += s
        text += f"📡 <b>{ch['title']}</b> — <b>{s}</b> ta\n"
    text += f"\n📨 Jami: <b>{total}</b> ta"
    await cb.message.edit_text(text, reply_markup=back_kb())
    await cb.answer()

@router.callback_query(F.data == "super_panel")
async def cb_super(cb: CallbackQuery):
    if not is_super(cb.from_user.id): return await cb.answer("❌", show_alert=True)
    users = await db.db_users_count(); chs = await db.db_get_all_channels(); total = await db.db_total_sent()
    text = f"👑 <b>Super Admin</b>\n\n👥 {users} | 📡 {len(chs)} | 📨 {total}\n\n"
    for ch in chs:
        ad = await db.db_get_ad(ch["channel_id"])
        ic = "✅" if (ad and ad["is_active"]) else "❌"
        text += f"• {ic} <b>{ch['title']}</b> | 👤 <code>{ch['owner_id']}</code>\n"
    kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="📣 Hammaga xabar", callback_data="broadcast")], [InlineKeyboardButton(text="🔙 Orqaga", callback_data="back")]])
    await cb.message.edit_text(text, reply_markup=kb)
    await cb.answer()

@router.callback_query(F.data == "broadcast")
async def cb_broadcast(cb: CallbackQuery):
    if not is_super(cb.from_user.id): return await cb.answer("⛔", show_alert=True)
    await db.db_clear_state(cb.from_user.id)
    await db.db_set_state(cb.from_user.id, "bc_wait_content", 0)
    await cb.message.edit_text(
        "📣 <b>Hammaga xabar yuborish</b>\n\n"
        "1️⃣ Xabar matnini yozing yoki rasm+caption yuboring:",
        reply_markup=back_kb()
    )
    await cb.answer()

@router.callback_query(F.data == "bc_skip_btn")
async def cb_bc_skip_btn(cb: CallbackQuery, bot: Bot):
    st = await db.db_get_state(cb.from_user.id)
    if not st or st.get("step") != "bc_wait_btn_text": return await cb.answer("Eskirgan", show_alert=True)
    await db.db_set_state(cb.from_user.id, "bc_preview", 0, st.get("photo_id"), st.get("text"))
    st = await db.db_get_state(cb.from_user.id)
    await show_bc_preview(cb, bot, st)

@router.callback_query(F.data == "bc_confirm_send")
async def cb_bc_confirm(cb: CallbackQuery, bot: Bot):
    st = await db.db_get_state(cb.from_user.id)
    if not st or st.get("step") != "bc_preview": return await cb.answer("Eskirgan", show_alert=True)
    await db.db_clear_state(cb.from_user.id)
    try:
        await cb.answer("📤 Yuborish boshlandi...")
    except Exception:
        pass
    
    users = await db.db_all_users()
    sent = 0
    text = st.get("text", "")
    photo_id = st.get("photo_id")
    btn_text = st.get("button_text")
    link = st.get("link")
    
    kb = None
    if btn_text and link:
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=btn_text, url=link)]])

    async def send_one(uid):
        try:
            if photo_id:
                await bot.send_photo(uid, photo_id, caption=text, parse_mode=ParseMode.HTML, reply_markup=kb)
            else:
                await bot.send_message(uid, text, parse_mode=ParseMode.HTML, reply_markup=kb, disable_web_page_preview=False)
            return 1
        except Exception:
            return 0

    batch_size = 15
    for i in range(0, len(users), batch_size):
        batch = users[i:i + batch_size]
        results = await asyncio.gather(*(send_one(uid) for uid in batch))
        sent += sum(results)
        if i + batch_size < len(users):
            await asyncio.sleep(0.6)
    
    done_text = f"✅ <b>Yuborildi!</b>\n\n📨 Jami: <b>{sent}</b> / {len(users)} ta foydalanuvchiga"
    done_kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back")]])
    try:
        await cb.message.edit_text(done_text, reply_markup=done_kb)
    except Exception:
        await cb.message.answer(done_text, reply_markup=done_kb)

@router.callback_query(F.data == "bc_cancel")
async def cb_bc_cancel(cb: CallbackQuery):
    await db.db_clear_state(cb.from_user.id)
    await cb.message.edit_text("❌ <b>Bekor qilindi.</b>", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back")]]))
    await cb.answer()

async def show_bc_preview(msg_or_cb, bot: Bot, st: dict):
    text = st.get("text", "")
    photo_id = st.get("photo_id")
    btn_text = st.get("button_text")
    link = st.get("link")
    
    preview_kb = None
    if btn_text and link:
        preview_kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text=btn_text, url=link)]])
    
    confirm_kb = InlineKeyboardMarkup(inline_keyboard=[
        [InlineKeyboardButton(text="✅ Tasdiqlash va yuborish", callback_data="bc_confirm_send")],
        [InlineKeyboardButton(text="❌ Bekor qilish", callback_data="bc_cancel")]
    ])
    
    is_cb = hasattr(msg_or_cb, "message")
    reply = msg_or_cb.message if is_cb else msg_or_cb
    
    await reply.answer("👁 <b>Xabar ko'rinishi:</b>")
    try:
        if photo_id:
            await reply.answer_photo(photo_id, caption=text, parse_mode=ParseMode.HTML, reply_markup=preview_kb)
        else:
            await reply.answer(text, parse_mode=ParseMode.HTML, reply_markup=preview_kb, disable_web_page_preview=False)
    except Exception as e:
        await db.db_clear_state(msg_or_cb.from_user.id)
        await reply.answer(f"❌ Xabar formatida xatolik (HTML yoki link noto'g'ri): <code>{html.escape(str(e))}</code>", reply_markup=back_kb())
        if is_cb: await msg_or_cb.answer()
        return
    await reply.answer("Tasdiqlaysizmi? Barcha foydalanuvchilarga yuboriladi.", reply_markup=confirm_kb)
    if is_cb: await msg_or_cb.answer()

@router.callback_query(F.data.startswith("confirm_"))
async def cb_confirm(cb: CallbackQuery, bot: Bot):
    ch_id = int(cb.data.split("_", 1)[1])
    st = await db.db_get_state(cb.from_user.id)
    if not st or st.get("step") != "waiting_confirm": return await cb.answer("Vaqt tugadi", show_alert=True)
    await db.db_set_ad(ch_id, st["text"], st["link"], st["button_text"], st.get("photo_id"), st.get("button2_text"), st.get("link2"))
    await db.db_clear_state(cb.from_user.id)
    await bot.send_message(cb.from_user.id, "✅ Reklama saqlandi!", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⚙️ Boshqaruv", callback_data=f"manage_{ch_id}")], [InlineKeyboardButton(text="🏠 Bosh menyu", callback_data="back")]]))
    await cb.answer()

@router.callback_query(F.data.startswith("cancel_"))
async def cb_cancel(cb: CallbackQuery):
    ch_id = int(cb.data.split("_", 1)[1])
    await db.db_clear_state(cb.from_user.id)
    cb.data = f"manage_{ch_id}"
    await cb_manage_channel(cb)

async def show_preview_and_confirm(msg_or_cb, bot: Bot, st: dict):
    ch_id = st["channel_id"]
    ch = await db.db_get_channel(ch_id)
    title = ch["title"] if ch else str(ch_id)
    uid = msg_or_cb.from_user.id
    fname = msg_or_cb.from_user.full_name
    
    safe_name = html.escape(fname or "Foydalanuvchi")
    safe_title = html.escape(title or str(ch_id))
    mention = f'<a href="tg://user?id={uid}">{safe_name}</a>'
    txt = st["text"].replace("{name}", mention).replace("{channel}", f"<b>{safe_title}</b>")
    caption = f"🎉 {mention}, tabriklaymiz!\n\n{txt}"
    
    keyboard = [[InlineKeyboardButton(text=st["button_text"], url=st["link"])]]
    if st.get("button2_text") and st.get("link2"):
        keyboard.append([InlineKeyboardButton(text=st["button2_text"], url=st["link2"])])
    kb = InlineKeyboardMarkup(inline_keyboard=keyboard)
    
    if hasattr(msg_or_cb, "message"): # CallbackQuery
        reply_func = msg_or_cb.message.answer
        if st.get("photo_id"): await msg_or_cb.message.answer_photo(st["photo_id"], caption=caption, reply_markup=kb)
        else: await msg_or_cb.message.answer(caption, reply_markup=kb)
        await msg_or_cb.message.answer("Tasdiqlaysizmi?", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"confirm_{ch_id}"), InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"cancel_{ch_id}")]]))
        await msg_or_cb.answer()
    else: # Message
        if st.get("photo_id"): await msg_or_cb.answer_photo(st["photo_id"], caption=caption, reply_markup=kb)
        else: await msg_or_cb.answer(caption, reply_markup=kb)
        await msg_or_cb.answer("Tasdiqlaysizmi?", reply_markup=InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="✅ Tasdiqlash", callback_data=f"confirm_{ch_id}"), InlineKeyboardButton(text="❌ Bekor qilish", callback_data=f"cancel_{ch_id}")]]))

@router.callback_query(F.data.startswith("skipbtn2_"))
async def cb_skipbtn2(cb: CallbackQuery, bot: Bot):
    ch_id = int(cb.data.split("_", 1)[1])
    st = await db.db_get_state(cb.from_user.id)
    if not st or st.get("step") != "wait_button2_text": return await cb.answer("Eskirgan so'rov", show_alert=True)
    await db.db_set_state(cb.from_user.id, "waiting_confirm", ch_id, st.get("photo_id"), st.get("text"), st.get("button_text"), st.get("link"))
    st = await db.db_get_state(cb.from_user.id)
    await show_preview_and_confirm(cb, bot, st)

@router.message(F.photo | (F.text & ~F.text.startswith("/")))
async def handle_input(msg: Message, bot: Bot):
    st = await db.db_get_state(msg.from_user.id)
    if not st: return
    step = st["step"]

    if step == "wait_photo_text":
        photo_id = None; text = ""
        if msg.photo: photo_id = msg.photo[-1].file_id; text = msg.caption or ""
        elif msg.text: photo_id = None; text = msg.text
        else: return
        await db.db_set_state(msg.from_user.id, "wait_button_text", st["channel_id"], photo_id, text)
        await msg.answer("2️⃣ Tugma nomini yozing")
        return

    if step == "wait_button_text":
        button_text = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "wait_link", st["channel_id"], st.get("photo_id"), st.get("text"), button_text)
        await msg.answer("3️⃣ Reklama ssilkasini yuboring (Masalan: https://t.me/...)")
        return

    if step == "wait_link":
        if not msg.text.startswith("http"): return await msg.answer("Link https:// bilan boshlanishi kerak!")
        link = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "wait_button2_text", st["channel_id"], st.get("photo_id"), st.get("text"), st.get("button_text"), link)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ O'tkazib yuborish (Faqat 1 ta tugma)", callback_data=f"skipbtn2_{st['channel_id']}")]])
        await msg.answer("4️⃣ Agar yana bir qo'shimcha tugma (masalan: Video darslik) qo'shmoqchi bo'lsangiz, uning nomini yozing.\nYo'qsa 'O'tkazib yuborish'ni bosing:", reply_markup=kb)
        return

    if step == "wait_button2_text":
        button2_text = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "wait_link2", st["channel_id"], st.get("photo_id"), st.get("text"), st.get("button_text"), st.get("link"), button2_text)
        await msg.answer("5️⃣ Ikkinchi tugma ssilkasini yuboring (Masalan: https://t.me/...)")
        return

    if step == "wait_link2":
        if not msg.text.startswith("http"): return await msg.answer("Link https:// bilan boshlanishi kerak!")
        link2 = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "waiting_confirm", st["channel_id"], st.get("photo_id"), st.get("text"), st.get("button_text"), st.get("link"), st.get("button2_text"), link2)
        st = await db.db_get_state(msg.from_user.id)
        await show_preview_and_confirm(msg, bot, st)
        return

    if step == "bc_wait_content":
        if not is_super(msg.from_user.id): return
        photo_id = None; text = ""
        if msg.photo: photo_id = msg.photo[-1].file_id; text = msg.caption or ""
        elif msg.text: text = msg.text
        else: return
        await db.db_set_state(msg.from_user.id, "bc_wait_btn_text", 0, photo_id, text)
        kb = InlineKeyboardMarkup(inline_keyboard=[[InlineKeyboardButton(text="⏭ Tugmasiz yuborish", callback_data="bc_skip_btn")]])
        await msg.answer("2️⃣ Tugma qo'shmoqchimisiz? Tugma nomini yozing.\nYo'qsa 'Tugmasiz yuborish' tugmasini bosing:", reply_markup=kb)
        return

    if step == "bc_wait_btn_text":
        if not is_super(msg.from_user.id): return
        btn_text = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "bc_wait_btn_link", 0, st.get("photo_id"), st.get("text"), btn_text)
        await msg.answer("3️⃣ Tugma ssilkasini yuboring (Masalan: https://t.me/...)")
        return

    if step == "bc_wait_btn_link":
        if not is_super(msg.from_user.id): return
        if not msg.text.startswith("http"): return await msg.answer("Link https:// bilan boshlanishi kerak!")
        link = msg.text.strip()
        await db.db_set_state(msg.from_user.id, "bc_preview", 0, st.get("photo_id"), st.get("text"), st.get("button_text"), link)
        st = await db.db_get_state(msg.from_user.id)
        await show_bc_preview(msg, bot, st)
        return
