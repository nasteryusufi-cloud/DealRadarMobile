import json
from datetime import UTC, datetime

import flet as ft

from core.models import DealType, GameDeal, StoreType
from services.comparator import (
    build_cross_store_map,
    find_cheaper_counterpart,
    normalize_title,
)
from services.scanner import MobileScanner

WATCHLIST_KEY = "dealradar.mobile.watchlist.v1"
DEALS_CACHE_KEY = "dealradar.mobile.deals_cache.v1"


def format_remaining(end_dt: datetime | None) -> tuple[str, bool] | None:
    if end_dt is None:
        return None
    if end_dt.tzinfo is None:
        end_dt = end_dt.replace(tzinfo=UTC)
    secs = int((end_dt - datetime.now(UTC)).total_seconds())
    if secs <= 0:
        return None
    hours = secs // 3600
    days = hours // 24
    if days >= 1:
        return f"⏳ {days}g {hours % 24}s", False
    if hours >= 1:
        return f"⏳ Son {hours}s!", True
    return f"⏳ {max(1, secs // 60)}dk!", True


async def run_mobile_app(page: ft.Page) -> None:
    page.title = "DealRadar Mobile"
    page.theme_mode = ft.ThemeMode.DARK
    page.theme = ft.Theme(color_scheme_seed=ft.Colors.BLUE)
    page.bgcolor = "#0d1117"
    page.padding = 0

    if page.platform in (
        ft.PagePlatform.WINDOWS,
        ft.PagePlatform.MACOS,
        ft.PagePlatform.LINUX,
    ):
        page.window.width = 420
        page.window.height = 860

    prefs = ft.SharedPreferences()
    launcher = ft.UrlLauncher()
    scanner = MobileScanner()

    state: dict = {
        "tab": 0,
        "filter": "all",
        "sort": "discount",
        "search_local": "",
        "usd_try": 50.0,
        "deals": [],
        "watchlist": {},
        "live_results": [],
        "last_scan_str": "",
    }

    async def load_local_state() -> None:
        try:
            raw_w = await prefs.get(WATCHLIST_KEY)
            if raw_w:
                items = json.loads(raw_w)
                state["watchlist"] = {k: GameDeal.from_dict(v) for k, v in items.items()}
        except Exception:
            state["watchlist"] = {}

        try:
            raw_c = await prefs.get(DEALS_CACHE_KEY)
            if raw_c:
                cached = json.loads(raw_c)
                state["usd_try"] = float(cached.get("usd_try", 50.0))
                state["last_scan_str"] = str(cached.get("last_scan", ""))
                state["deals"] = [GameDeal.from_dict(d) for d in cached.get("deals", [])]
                rate_badge.content.value = f"1$ = {state['usd_try']:.2f}₺"
        except Exception:
            pass

    async def save_watchlist() -> None:
        payload = {k: v.to_dict() for k, v in state["watchlist"].items()}
        await prefs.set(WATCHLIST_KEY, json.dumps(payload, ensure_ascii=False))

    async def save_deals_cache() -> None:
        payload = {
            "usd_try": state["usd_try"],
            "last_scan": state["last_scan_str"],
            "deals": [d.to_dict() for d in state["deals"][:100]],
        }
        await prefs.set(DEALS_CACHE_KEY, json.dumps(payload, ensure_ascii=False))

    def show_toast(msg: str) -> None:
        page.show_dialog(ft.SnackBar(ft.Text(msg)))

    rate_badge = ft.Container(
        content=ft.Text("1$ = --₺", size=12, weight=ft.FontWeight.BOLD, color="#58a6ff"),
        bgcolor="#1c2433",
        border=ft.Border.all(1, "#2d3b52"),
        border_radius=12,
        padding=ft.Padding.symmetric(horizontal=10, vertical=4),
    )

    progress_bar = ft.ProgressBar(visible=False, color="#3fb950", bgcolor="#21262d")
    content_list = ft.ListView(expand=True, spacing=10, padding=12)

    local_search_field = ft.TextField(
        hint_text="Fırsatlarda oyun ara...",
        prefix_icon=ft.Icons.SEARCH,
        border_radius=12,
        bgcolor="#161b22",
        border_color="#30363d",
        text_size=14,
        dense=True,
    )

    live_search_field = ft.TextField(
        hint_text="Steam & Epic'te oyun ara...",
        prefix_icon=ft.Icons.SEARCH,
        border_radius=12,
        bgcolor="#161b22",
        border_color="#30363d",
        text_size=14,
        expand=True,
        dense=True,
    )

    wishlist_field = ft.TextField(
        hint_text="SteamID64 veya profil linki...",
        border_radius=10,
        bgcolor="#0d1117",
        border_color="#30363d",
        text_size=13,
        expand=True,
        dense=True,
    )

    def make_badge(text: str, bg: str, fg: str) -> ft.Container:
        return ft.Container(
            content=ft.Text(text, size=10, weight=ft.FontWeight.BOLD, color=fg),
            bgcolor=bg,
            border_radius=6,
            padding=ft.Padding.symmetric(horizontal=7, vertical=2),
        )

    def format_price_text(deal: GameDeal) -> tuple[str, str]:
        if deal.deal_type == DealType.FREE_NOW:
            return "0.00 TL (Ücretsiz)", "#f0b429"
        if deal.final_price == 0 and deal.original_price == 0:
            return "Ücretsiz / Fiyat Yok", "#8b949e"
        try_str = (
            f" (~{deal.price_try:.0f}₺)"
            if deal.currency == "USD" and deal.price_try is not None
            else ""
        )
        return f"{deal.final_price:.2f} {deal.currency}{try_str}", "#3fb950"

    def open_game_sheet(deal: GameDeal) -> None:
        is_watched = deal.unique_key in state["watchlist"]
        active_deal = state["watchlist"].get(deal.unique_key, deal)
        price_text, price_color = format_price_text(active_deal)
        other_store = "Epic" if active_deal.store == StoreType.STEAM else "Steam"

        compare_lbl = ft.Text(
            f"{other_store} mağazasında fiyat kıyaslamak için butona dokun.",
            size=12,
            color="#8b949e",
        )
        compare_btn = ft.OutlinedButton(
            content=f"⚡ {other_store} Fiyatını Kıyasla",
        )

        target_tf = ft.TextField(
            label="Hedef Fiyat (TL - boş bırakılırsa kapalı)",
            value=(str(int(active_deal.target_price_try)) if active_deal.target_price_try else ""),
            keyboard_type=ft.KeyboardType.NUMBER,
            hint_text="Örn: 250",
            dense=True,
        )

        async def do_compare(_e) -> None:
            compare_btn.disabled = True
            compare_lbl.value = f"{other_store} kontrol ediliyor..."
            page.update()
            try:
                matches = await scanner.search_other_store(active_deal.title, active_deal.store)
                norm = normalize_title(active_deal.title)
                best = next(
                    (m for m in matches if normalize_title(m.title) == norm),
                    matches[0] if matches else None,
                )
                if best is None:
                    compare_lbl.value = f"{other_store} mağazasında bulunamadı."
                elif best.price_try is not None and active_deal.price_try is not None:
                    diff = active_deal.price_try - best.price_try
                    if diff > 5:
                        compare_lbl.value = (
                            f"⚡ {other_store}'te {best.price_try:.0f}₺ "
                            f"({diff:.0f}₺ DAHA UCUZ!): {best.title}"
                        )
                        compare_lbl.color = "#ff7b72"
                    elif diff < -5:
                        compare_lbl.value = (
                            f"✅ Şu an bu mağaza {-diff:.0f}₺ daha avantajlı! "
                            f"({other_store}: {best.price_try:.0f}₺)"
                        )
                        compare_lbl.color = "#3fb950"
                    else:
                        compare_lbl.value = f"{other_store} fiyatı benzer: {best.price_try:.0f}₺"
                else:
                    compare_lbl.value = f"{other_store}: {best.final_price} {best.currency}"
            except Exception as exc:
                compare_lbl.value = f"Kıyaslama hatası: {exc}"
            finally:
                compare_btn.disabled = False
                page.update()

        compare_btn.on_click = do_compare

        async def save_watch_and_target(_e) -> None:
            val_str = (target_tf.value or "").strip().replace(",", ".")
            try:
                active_deal.target_price_try = float(val_str) if val_str else None
            except ValueError:
                show_toast("Geçerli bir sayı gir.")
                return
            state["watchlist"][active_deal.unique_key] = active_deal
            await save_watchlist()
            page.pop_dialog()
            render_current_tab()
            show_toast(f"{active_deal.title} kaydedildi ★")

        async def remove_watch(_e) -> None:
            state["watchlist"].pop(active_deal.unique_key, None)
            await save_watchlist()
            page.pop_dialog()
            render_current_tab()
            show_toast("Takipten çıkarıldı")

        async def open_store(_e) -> None:
            await launcher.launch_url(active_deal.url)

        rem = format_remaining(active_deal.discount_end)
        rem_info = f"  •  {rem[0]}" if rem else ""
        orig_info = (
            f"Normalde: {active_deal.original_price:.2f} {active_deal.currency}"
            if active_deal.original_price > active_deal.final_price
            else ""
        )

        banner = (
            ft.Image(
                src=active_deal.image_url,
                height=150,
                width=380,
                fit=ft.BoxFit.COVER,
                border_radius=10,
            )
            if active_deal.image_url
            else ft.Container(height=0)
        )

        btn_controls: list[ft.Control] = [
            ft.Button(content="Takibe Kaydet ★", on_click=save_watch_and_target),
            ft.OutlinedButton(content="Mağazada Aç ↗", on_click=open_store),
        ]
        if is_watched:
            btn_controls.append(ft.TextButton(content="Takipten Çıkar", on_click=remove_watch))

        sheet = ft.BottomSheet(
            bgcolor="#161b22",
            scrollable=True,
            content=ft.Container(
                padding=18,
                content=ft.Column(
                    tight=True,
                    spacing=10,
                    controls=[
                        banner,
                        ft.Text(
                            active_deal.title,
                            size=17,
                            weight=ft.FontWeight.BOLD,
                        ),
                        ft.Text(
                            f"{active_deal.store.value.upper()}  •  {price_text}{rem_info}",
                            size=14,
                            weight=ft.FontWeight.W_600,
                            color=price_color,
                        ),
                        ft.Text(orig_info, size=12, color="#8b949e")
                        if orig_info
                        else ft.Container(height=0),
                        compare_btn,
                        compare_lbl,
                        target_tf,
                        ft.Row(wrap=True, spacing=8, controls=btn_controls),
                    ],
                ),
            ),
        )
        page.show_dialog(sheet)

    def build_deal_card(
        deal: GameDeal,
        cheaper_peer: tuple[str, float] | None = None,
    ) -> ft.Container:
        is_watched = deal.unique_key in state["watchlist"]

        badges: list[ft.Control] = [
            make_badge(
                deal.store.value.upper(),
                "#16324f" if deal.store == StoreType.STEAM else "#2b2142",
                "#58a6ff" if deal.store == StoreType.STEAM else "#c084fc",
            )
        ]

        if deal.deal_type == DealType.FREE_NOW:
            badges.append(make_badge("BEDAVA", "#9e6a03", "#ffffff"))
        elif deal.deal_type == DealType.FREE_UPCOMING:
            badges.append(make_badge("YAKINDA BEDAVA", "#1f6feb", "#ffffff"))
        elif deal.discount_percent > 0:
            badges.append(make_badge(f"-{deal.discount_percent}%", "#1a4731", "#3fb950"))

        if cheaper_peer is not None:
            p_store, p_price = cheaper_peer
            badges.append(make_badge(f"⚡ {p_store.upper()}: {p_price:.0f}₺", "#3d1e26", "#ff7b72"))

        if (
            deal.target_price_try is not None
            and deal.price_try is not None
            and deal.price_try <= deal.target_price_try
        ):
            badges.append(make_badge("🎯 HEDEF!", "#3b2e13", "#f0b429"))

        rem = format_remaining(deal.discount_end)
        if rem is not None:
            r_text, urgent = rem
            badges.append(
                make_badge(
                    r_text,
                    "#491d1d" if urgent else "#21262d",
                    "#ffa198" if urgent else "#8b949e",
                )
            )

        price_text, price_color = format_price_text(deal)

        async def on_toggle_watch(_e) -> None:
            if deal.unique_key in state["watchlist"]:
                state["watchlist"].pop(deal.unique_key, None)
                show_toast(f"{deal.title} takipten çıkarıldı")
            else:
                state["watchlist"][deal.unique_key] = deal
                show_toast(f"{deal.title} takibe eklendi ★")
            await save_watchlist()
            render_current_tab()

        async def on_open_store(_e) -> None:
            await launcher.launch_url(deal.url)

        thumb = (
            ft.Image(
                src=deal.image_url,
                width=112,
                height=68,
                fit=ft.BoxFit.COVER,
                border_radius=8,
            )
            if deal.image_url
            else ft.Container(
                width=112,
                height=68,
                bgcolor="#0d1117",
                border_radius=8,
                alignment=ft.Alignment.CENTER,
                content=ft.Text("OYUN", size=11, color="#484f58"),
            )
        )

        return ft.Container(
            bgcolor="#161b22",
            border=ft.Border.all(1, "#21262d"),
            border_radius=12,
            padding=10,
            on_click=lambda _e: open_game_sheet(deal),
            content=ft.Column(
                spacing=6,
                controls=[
                    ft.Row(
                        spacing=10,
                        vertical_alignment=ft.CrossAxisAlignment.START,
                        controls=[
                            thumb,
                            ft.Column(
                                expand=True,
                                spacing=4,
                                controls=[
                                    ft.Row(wrap=True, spacing=4, controls=badges),
                                    ft.Text(
                                        deal.title,
                                        size=14,
                                        weight=ft.FontWeight.BOLD,
                                        max_lines=2,
                                        overflow=ft.TextOverflow.ELLIPSIS,
                                    ),
                                    ft.Text(
                                        price_text,
                                        size=13,
                                        weight=ft.FontWeight.W_600,
                                        color=price_color,
                                    ),
                                ],
                            ),
                        ],
                    ),
                    ft.Row(
                        alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
                        controls=[
                            ft.Text("Detay için dokun", size=11, color="#6e7681"),
                            ft.Row(
                                spacing=4,
                                controls=[
                                    ft.IconButton(
                                        icon=(
                                            ft.Icons.STAR if is_watched else ft.Icons.STAR_BORDER
                                        ),
                                        icon_color="#f0b429" if is_watched else "#8b949e",
                                        on_click=on_toggle_watch,
                                    ),
                                    ft.OutlinedButton(
                                        content="Mağaza ↗",
                                        on_click=on_open_store,
                                    ),
                                ],
                            ),
                        ],
                    ),
                ],
            ),
        )

    def set_filter(key: str) -> None:
        state["filter"] = key
        render_current_tab()

    def toggle_sort(_e) -> None:
        state["sort"] = "price" if state["sort"] == "discount" else "discount"
        render_current_tab()

    def build_filter_bar() -> ft.Row:
        chips = [
            ("all", "Tümü"),
            ("free", "🎁 Bedava"),
            ("super", "🔥 %60+"),
            ("steam", "Steam"),
            ("epic", "Epic"),
        ]
        sort_lbl = "Sıra: En Ucuz ₺" if state["sort"] == "price" else "Sıra: İndirim %"
        controls: list[ft.Control] = [
            ft.Chip(
                label=ft.Text(label, size=12),
                selected=state["filter"] == key,
                on_select=lambda _e, k=key: set_filter(k),
            )
            for key, label in chips
        ]
        controls.append(ft.TextButton(content=sort_lbl, on_click=toggle_sort))
        return ft.Row(scroll=ft.ScrollMode.AUTO, spacing=6, controls=controls)

    def build_watchlist_alert_banner() -> ft.Container | None:
        hits = [
            w
            for w in state["watchlist"].values()
            if w.deal_type == DealType.FREE_NOW
            or w.discount_percent >= 50
            or (
                w.target_price_try is not None
                and w.price_try is not None
                and w.price_try <= w.target_price_try
            )
        ]
        if not hits:
            return None
        return ft.Container(
            bgcolor="#1a3b28",
            border=ft.Border.all(1, "#2ea043"),
            border_radius=10,
            padding=10,
            on_click=lambda _e: switch_tab(1),
            content=ft.Row(
                spacing=8,
                controls=[
                    ft.Icon(ft.Icons.NOTIFICATIONS_ACTIVE, color="#3fb950", size=20),
                    ft.Text(
                        f"Takip listende {len(hits)} oyunda süper fırsat / hedef fiyat var!",
                        size=12,
                        weight=ft.FontWeight.W_600,
                        color="#e6edf3",
                        expand=True,
                    ),
                ],
            ),
        )

    async def on_import_wishlist(_e) -> None:
        raw = (wishlist_field.value or "").strip()
        if not raw:
            show_toast("SteamID64 veya profil linki gir.")
            return
        progress_bar.visible = True
        page.update()
        try:
            imported = await scanner.import_wishlist(raw)
            for d in imported:
                state["watchlist"][d.unique_key] = d
            await save_watchlist()
            show_toast(f"{len(imported)} oyun Takip Listene eklendi!")
        except Exception as exc:
            show_toast(f"Hata: {exc}")
        finally:
            progress_bar.visible = False
            render_current_tab()

    async def on_run_live_search(_e) -> None:
        q = (live_search_field.value or "").strip()
        if not q:
            return
        progress_bar.visible = True
        page.update()
        try:
            state["live_results"] = await scanner.search_both(q)
        except Exception as exc:
            show_toast(f"Arama hatası: {exc}")
        finally:
            progress_bar.visible = False
            render_current_tab()

    live_search_field.on_submit = on_run_live_search

    def on_local_search_change(_e) -> None:
        state["search_local"] = (local_search_field.value or "").strip().lower()
        render_current_tab()

    local_search_field.on_change = on_local_search_change

    top_controls_holder = ft.Column(spacing=8)
    top_controls_box = ft.Container(
        padding=ft.Padding.symmetric(horizontal=12),
        content=top_controls_holder,
    )

    def render_current_tab() -> None:
        tab = state["tab"]
        top_controls_holder.controls.clear()
        content_list.controls.clear()

        if tab == 0:
            banner = build_watchlist_alert_banner()
            if banner is not None:
                top_controls_holder.controls.append(banner)
            top_controls_holder.controls.extend([local_search_field, build_filter_bar()])

            deals: list[GameDeal] = list(state["deals"])
            grouped = build_cross_store_map(deals)

            flt = state["filter"]
            q = state["search_local"]
            filtered: list[GameDeal] = []
            for d in deals:
                if flt == "free" and d.deal_type not in (
                    DealType.FREE_NOW,
                    DealType.FREE_UPCOMING,
                ):
                    continue
                if flt == "super" and d.discount_percent < 60:
                    continue
                if flt == "steam" and d.store != StoreType.STEAM:
                    continue
                if flt == "epic" and d.store != StoreType.EPIC:
                    continue
                if q and q not in d.title.lower():
                    continue
                filtered.append(d)

            if state["sort"] == "price":
                filtered.sort(
                    key=lambda x: (
                        0 if x.deal_type == DealType.FREE_NOW else 1,
                        x.price_try if x.price_try is not None else 999999.0,
                    )
                )
            else:
                filtered.sort(
                    key=lambda x: (
                        1 if x.deal_type == DealType.FREE_NOW else 0,
                        x.discount_percent,
                    ),
                    reverse=True,
                )

            if state["last_scan_str"]:
                content_list.controls.append(
                    ft.Text(
                        f"{len(filtered)} fırsat  •  Son güncelleme: {state['last_scan_str']}",
                        size=11,
                        color="#8b949e",
                    )
                )

            if not filtered:
                content_list.controls.append(
                    ft.Text("Gösterilecek fırsat yok. Yenile butonuna bas!", color="#8b949e")
                )
            else:
                for d in filtered[:60]:
                    cheaper = find_cheaper_counterpart(d, grouped)
                    content_list.controls.append(build_deal_card(d, cheaper_peer=cheaper))

        elif tab == 1:
            top_controls_holder.controls.append(
                ft.Row(
                    spacing=8,
                    controls=[
                        wishlist_field,
                        ft.Button(content="Çek", on_click=on_import_wishlist),
                    ],
                )
            )
            watched_list = list(state["watchlist"].values())
            if not watched_list:
                content_list.controls.append(
                    ft.Text(
                        "Takip listen boş. Kartlara dokunup hedef fiyat koyabilir veya "
                        "Steam İstek Listeni çekebilirsin!",
                        color="#8b949e",
                    )
                )
            else:
                grouped = build_cross_store_map(state["deals"])
                for w in watched_list:
                    cheaper = find_cheaper_counterpart(w, grouped)
                    content_list.controls.append(build_deal_card(w, cheaper_peer=cheaper))

        elif tab == 2:
            top_controls_holder.controls.append(
                ft.Row(
                    spacing=8,
                    controls=[
                        live_search_field,
                        ft.Button(content="Ara", on_click=on_run_live_search),
                    ],
                )
            )
            results: list[GameDeal] = state["live_results"]
            if not results:
                content_list.controls.append(
                    ft.Text(
                        "Cyberpunk, Hades veya RDR2 yazıp Steam & Epic'te canlı ara.",
                        color="#8b949e",
                    )
                )
            else:
                for d in results:
                    content_list.controls.append(build_deal_card(d))

        page.update()

    def switch_tab(idx: int) -> None:
        state["tab"] = idx
        page.navigation_bar.selected_index = idx
        render_current_tab()

    async def refresh_data(_e=None) -> None:
        progress_bar.visible = True
        page.update()
        try:
            watched_vals = list(state["watchlist"].values())
            res = await scanner.scan_all(watched=watched_vals)
            state["usd_try"] = res.usd_try_rate
            state["deals"] = res.deals
            state["last_scan_str"] = datetime.now().strftime("%H:%M")
            rate_badge.content.value = f"1$ = {res.usd_try_rate:.2f}₺"

            by_key = {d.unique_key: d for d in res.deals}
            updated = False
            for k, old_w in list(state["watchlist"].items()):
                if k in by_key:
                    fresh = by_key[k]
                    fresh.target_price_try = old_w.target_price_try
                    state["watchlist"][k] = fresh
                    updated = True
            if updated:
                await save_watchlist()
            await save_deals_cache()
        except Exception as exc:
            show_toast(f"Çevrimdışı mod / Hata: {exc}")
        finally:
            progress_bar.visible = False
            render_current_tab()

    def on_nav_change(e: ft.ControlEvent) -> None:
        state["tab"] = int(e.control.selected_index or 0)
        render_current_tab()

    page.appbar = ft.AppBar(
        bgcolor="#111620",
        title=ft.Text("DealRadar", weight=ft.FontWeight.BOLD, size=20),
        actions=[
            rate_badge,
            ft.IconButton(
                icon=ft.Icons.REFRESH,
                tooltip="Yenile",
                on_click=refresh_data,
            ),
        ],
    )

    page.navigation_bar = ft.NavigationBar(
        bgcolor="#111620",
        selected_index=0,
        on_change=on_nav_change,
        destinations=[
            ft.NavigationBarDestination(
                icon=ft.Icons.LOCAL_FIRE_DEPARTMENT_OUTLINED,
                selected_icon=ft.Icons.LOCAL_FIRE_DEPARTMENT,
                label="Fırsatlar",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.STAR_BORDER,
                selected_icon=ft.Icons.STAR,
                label="Takip Listem",
            ),
            ft.NavigationBarDestination(
                icon=ft.Icons.SEARCH,
                label="Ara",
            ),
        ],
    )

    page.add(
        ft.SafeArea(
            expand=True,
            content=ft.Column(
                expand=True,
                spacing=8,
                controls=[
                    progress_bar,
                    top_controls_box,
                    content_list,
                ],
            ),
        )
    )

    await load_local_state()
    render_current_tab()
    page.run_task(refresh_data)
