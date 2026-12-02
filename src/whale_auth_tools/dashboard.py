"""Streamlit dashboard for browsing questionnaire submissions and approving accounts.

Run with ``whale-auth-tools dashboard`` (extra arguments go to
``streamlit run``) or ``streamlit run src/whale_auth_tools/dashboard.py``.

Data source is chosen from the environment:

* ``WHALE_AUTH_API_URL`` set: submissions are always fetched from that service
  using ``WHALE_AUTH_API_TOKEN``. This is how the Helm chart runs it.
* otherwise: the viewer picks a SQLite file (default ``DATABASE_PATH``) or
  enters an API URL and token in the sidebar.

Access: with ``OPENWEBUI_URL`` set, only Open WebUI administrators get in. The
dashboard must then be served on Open WebUI's hostname (under a path) so the
browser sends Open WebUI's session cookie; see ``open_webui_auth``.
``OPENWEBUI_LOGIN_URL`` is where signed-out users are sent (default ``/auth``).
``DASHBOARD_REQUIRE_LOGIN=true`` refuses to show data when ``OPENWEBUI_URL`` is
not set; the Helm chart sets it whenever the dashboard is routed.

Approval: with ``OPENWEBUI_URL`` set, the submissions table shows each
submission's Open WebUI account status, and administrators can select pending
accounts and promote them to ``user``. Calls use the administrator's own Open
WebUI session; see ``open_webui_users``. The dashboard never writes to the
questionnaire store.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
import os
from pathlib import Path

import altair as alt
import httpx
import pandas as pd
import streamlit as st

from whale_auth_tools.open_webui_auth import (
    SESSION_COOKIE,
    OpenWebUIUnavailable,
    SessionUser,
    fetch_session_user,
)
from whale_auth_tools.open_webui_users import (
    ACCOUNT_VERIFIED_GROUP,
    PENDING_ROLE,
    Account,
    approve_pending_user,
    fetch_accounts,
)
from whale_auth_tools.models import PlannedUse, Position, SciLifeLabAffiliation, StoredSubmission
from whale_auth_tools.store import QuestionnaireStore

API_MAX_LIMIT = 500  # Server-side cap on GET /api/v1/questionnaire/submissions.
BAR_COLOR = "#3b6fd8"
NO_ACCOUNT = "no account"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class AdminSession:
    """The signed-in administrator's Open WebUI session."""

    url: str
    token: str


def fetch_from_api(base_url: str, token: str, limit: int) -> list[StoredSubmission]:
    response = httpx.get(
        f"{base_url.rstrip('/')}/api/v1/questionnaire/submissions",
        params={"limit": limit},
        headers={"Authorization": f"Bearer {token}"},
        timeout=15,
    )
    response.raise_for_status()
    return [StoredSubmission.model_validate(item) for item in response.json()]


def fetch_from_sqlite(database_path: Path, limit: int) -> list[StoredSubmission]:
    if not database_path.exists():
        raise FileNotFoundError(f"No database at {database_path}")
    return QuestionnaireStore(database_path).list(limit)


@st.cache_data(ttl=60, show_spinner="Loading submissions…")
def load_submissions(source: str, location: str, token: str, limit: int) -> pd.DataFrame:
    if source == "api":
        submissions = fetch_from_api(location, token, limit)
    else:
        submissions = fetch_from_sqlite(Path(location), limit)
    frame = pd.DataFrame(
        [
            {
                "id": str(item.id),
                "submitted_at": item.submitted_at,
                "organisation": item.organisation,
                "positions": [p.value for p in item.positions],
                "position_other": item.position_other,
                "affiliation": item.scilifelab_affiliation.value,
                "affiliation_other": item.scilifelab_affiliation_other,
                "planned_uses": [u.value for u in item.planned_uses],
                "planned_use_other": item.planned_use_other,
                "add_to_slack": item.add_to_slack,
                "contact_email": item.contact_email,
            }
            for item in submissions
        ]
    )
    if not frame.empty:
        frame["submitted_at"] = pd.to_datetime(frame["submitted_at"], utc=True)
    return frame


@st.cache_data(ttl=30, show_spinner="Loading Open WebUI accounts…")
def load_accounts(base_url: str, token: str) -> dict[str, Account]:
    return fetch_accounts(base_url, token)


def with_account_status(frame: pd.DataFrame, accounts: dict[str, Account] | None) -> pd.DataFrame:
    """Add each submission's Open WebUI account status, matched by account email.

    ``accounts`` is None when Open WebUI could not be asked; statuses are then
    ``unknown`` and nothing can be approved.
    """

    def account(email: object) -> Account | None:
        return accounts.get(email.casefold()) if accounts and isinstance(email, str) else None

    matched = frame["contact_email"].map(account)
    return frame.assign(
        account_status=matched.map(
            lambda item: item.role if item else (UNKNOWN if accounts is None else NO_ACCOUNT)
        ),
        account_id=matched.map(lambda item: item.id if item else None),
        account_groups=matched.map(lambda item: list(item.groups) if item else []),
    )


ROW_HEIGHT = 32  # Pixels per category in horizontal bar charts.
# Space Streamlit needs around the plot for the title and x axis (measured).
CHROME_HEIGHT = 90
COUNTS_CHROME_HEIGHT = 130  # Also has an x-axis title.
MIN_DAYS = 14  # Shortest time span shown, so a single day is not one huge bar.


def render_counts(container, counts: pd.Series, title: str) -> None:
    """Horizontal bar chart of category counts, sorted by size.

    The element height is set explicitly: Streamlit fits the chart into the
    element, so letting it size itself squeezes few-category charts to nothing.
    """

    data = counts.rename_axis("category").reset_index(name="count")
    plot_height = ROW_HEIGHT * max(len(data), 3)
    chart = (
        alt.Chart(data, title=title)
        .mark_bar(color=BAR_COLOR, cornerRadiusEnd=4, size=ROW_HEIGHT * 0.65)
        .encode(
            x=alt.X("count:Q", title="Submissions", axis=alt.Axis(tickMinStep=1)),
            y=alt.Y("category:N", sort="-x", title=None, axis=alt.Axis(labelLimit=220)),
            tooltip=[alt.Tooltip("category:N", title=title), "count:Q"],
        )
        .properties(height=plot_height)
    )
    container.altair_chart(chart, width="stretch", height=plot_height + COUNTS_CHROME_HEIGHT)


def sidebar_source() -> tuple[str, str, str, int]:
    st.sidebar.header("Data source")
    api_url = os.environ.get("WHALE_AUTH_API_URL", "")
    if api_url:
        # Configured deployment: the source is fixed so a viewer cannot point the
        # server-side API token at a URL of their choosing.
        st.sidebar.caption(f"Service API at `{api_url}`")
        source, location = "api", api_url
        token = os.environ.get("WHALE_AUTH_API_TOKEN", "")
        if not token:
            token = st.sidebar.text_input("API token", type="password")
    else:
        source = st.sidebar.radio(
            "Read from",
            ["sqlite", "api"],
            format_func={"api": "Service API", "sqlite": "SQLite file"}.get,
        )
        if source == "api":
            location = st.sidebar.text_input("API base URL", "http://localhost:8080")
            token = st.sidebar.text_input("API token", type="password")
    if source == "api":
        limit = st.sidebar.slider("Max submissions", 10, API_MAX_LIMIT, API_MAX_LIMIT, step=10)
    else:
        location = st.sidebar.text_input(
            "Database path", os.environ.get("DATABASE_PATH", "./data/questionnaires.sqlite3")
        )
        token = ""
        limit = st.sidebar.number_input("Max submissions", 1, 1_000_000, 10_000)
    if st.sidebar.button("Refresh"):
        load_submissions.clear()
    return source, location, token, int(limit)


def apply_filters(frame: pd.DataFrame) -> pd.DataFrame:
    first_day = frame["submitted_at"].min().date()
    last_day = frame["submitted_at"].max().date()

    has_accounts = "account_status" in frame
    cols = st.columns([2, 2, 2, 2, 1.6])
    date_range = cols[0].date_input(
        "Submitted between", (first_day, last_day), min_value=first_day, max_value=last_day
    )
    positions = cols[1].multiselect("Position", [p.value for p in Position])
    affiliations = cols[2].multiselect(
        "SciLifeLab affiliation", [a.value for a in SciLifeLabAffiliation]
    )
    uses = cols[3].multiselect("Planned use", [u.value for u in PlannedUse])
    slack_only = cols[4].toggle("Slack opt-in", help="Only submissions that asked for a Slack invitation")
    pending_only = verified_only = False
    if has_accounts:
        pending_only = cols[4].toggle("Pending only", help="Only accounts awaiting approval")
        verified_only = cols[4].toggle(
            "Account verified",
            help=f"Only accounts in the Open WebUI group '{ACCOUNT_VERIFIED_GROUP}'",
        )
    search = st.text_input(
        "Search organisation, email or free-text answers", placeholder="e.g. Uppsala"
    )

    mask = pd.Series(True, index=frame.index)
    if isinstance(date_range, tuple) and len(date_range) == 2:
        start, end = date_range
        days = frame["submitted_at"].dt.date
        mask &= (days >= start) & (days <= end)
    if positions:
        mask &= frame["positions"].apply(lambda values: bool(set(values) & set(positions)))
    if affiliations:
        mask &= frame["affiliation"].isin(affiliations)
    if uses:
        mask &= frame["planned_uses"].apply(lambda values: bool(set(values) & set(uses)))
    if pending_only:
        mask &= frame["account_status"] == PENDING_ROLE
    if verified_only:
        mask &= frame["account_groups"].apply(lambda groups: ACCOUNT_VERIFIED_GROUP in groups)
    if slack_only:
        mask &= frame["add_to_slack"]
    if search:
        text_columns = [
            "organisation",
            "contact_email",
            "position_other",
            "affiliation_other",
            "planned_use_other",
        ]
        haystack = frame[text_columns].fillna("").agg(" ".join, axis=1)
        mask &= haystack.str.contains(search, case=False, regex=False)
    return frame[mask]


def render_overview(frame: pd.DataFrame) -> None:
    week_ago = pd.Timestamp(date.today() - timedelta(days=7), tz="UTC")
    has_accounts = "account_status" in frame
    kpis = st.columns(5 if has_accounts else 4)
    kpis[0].metric("Submissions", len(frame))
    kpis[1].metric("Last 7 days", int((frame["submitted_at"] >= week_ago).sum()))
    kpis[2].metric("Organisations", frame["organisation"].str.casefold().nunique())
    kpis[3].metric("Slack opt-ins", int(frame["add_to_slack"].sum()))
    if has_accounts:
        kpis[4].metric("Awaiting approval", int((frame["account_status"] == PENDING_ROLE).sum()))

    per_day = (
        frame.set_index("submitted_at")
        .resample("D")
        .size()
        .rename("count")
        .rename_axis("day")
    )
    last_day = per_day.index.max()
    first_day = min(per_day.index.min(), last_day - pd.Timedelta(days=MIN_DAYS - 1))
    per_day = (
        per_day.reindex(pd.date_range(first_day, last_day, freq="D"), fill_value=0)
        .rename_axis("day")
        .reset_index()
    )
    st.altair_chart(
        alt.Chart(per_day, title="Submissions per day")
        .mark_bar(color=BAR_COLOR, cornerRadiusEnd=4, width={"band": 0.8})
        .encode(
            x=alt.X(
                "yearmonthdate(day):T",
                title=None,
                axis=alt.Axis(format="%b %d", labelAngle=0),
            ),
            y=alt.Y("count:Q", title="Submissions", axis=alt.Axis(tickMinStep=1)),
            tooltip=[alt.Tooltip("yearmonthdate(day):T", title="Day"), "count:Q"],
        )
        .properties(height=220),
        width="stretch",
        height=220 + CHROME_HEIGHT,
    )

    left, right = st.columns(2)
    render_counts(left, frame["positions"].explode().value_counts(), "Positions")
    render_counts(right, frame["planned_uses"].explode().value_counts(), "Planned uses")
    render_counts(left, frame["affiliation"].value_counts(), "SciLifeLab affiliation")
    render_counts(right, frame["organisation"].value_counts().head(15), "Top organisations")


LEADING_COLUMNS = ("id", "submitted_at", "account_status", "account_groups", "contact_email")


def render_table(frame: pd.DataFrame, admin: AdminSession | None) -> None:
    display = frame.assign(
        positions=frame["positions"].str.join(", "),
        planned_uses=frame["planned_uses"].str.join(", "),
    ).drop(columns=["account_id"], errors="ignore")
    if "account_groups" in display:
        display["account_groups"] = display["account_groups"].str.join(", ")
    can_approve = admin is not None and "account_id" in frame
    show_approval_results()
    if can_approve:
        st.caption("Select pending accounts in the table to approve them.")

    # A new key after each approval round clears the selection.
    event = st.dataframe(
        display,
        hide_index=True,
        width="stretch",
        key=f"submissions-{st.session_state.get('approval_round', 0)}",
        on_select="rerun" if can_approve else "ignore",
        selection_mode="multi-row",
        column_config={
            "id": st.column_config.TextColumn("ID", width="small"),
            "submitted_at": st.column_config.DatetimeColumn(
                "Submitted (UTC)", format="YYYY-MM-DD HH:mm"
            ),
            "account_status": "Account",
            "account_groups": "Groups",
            "organisation": "Organisation",
            "positions": "Positions",
            "position_other": "Position (other)",
            "affiliation": "Affiliation",
            "affiliation_other": "Affiliation (other)",
            "planned_uses": "Planned uses",
            "planned_use_other": "Planned use (other)",
            "add_to_slack": st.column_config.CheckboxColumn("Slack"),
            "contact_email": "Contact email",
        },
        column_order=[
            column
            for column in LEADING_COLUMNS
            if column in display
        ]
        + [column for column in display.columns if column not in LEADING_COLUMNS],
    )

    left, right = st.columns([1, 3], vertical_alignment="center")
    left.download_button(
        "Download CSV",
        display.to_csv(index=False).encode(),
        file_name=f"questionnaire-submissions-{date.today().isoformat()}.csv",
        mime="text/csv",
    )
    if not can_approve:
        return
    selected = frame.iloc[event.selection.rows]
    pending = selected[selected["account_status"] == PENDING_ROLE]
    if right.button(
        f"Approve {len(pending)} selected",
        type="primary",
        disabled=pending.empty,
        help="Give the selected pending accounts the Open WebUI role 'user'.",
    ):
        confirm_approval(pending, admin)
    if len(selected) > len(pending):
        right.caption(f"{len(selected) - len(pending)} selected submissions are not pending and are skipped.")


@st.dialog("Approve accounts")
def confirm_approval(pending: pd.DataFrame, admin: AdminSession) -> None:
    st.write(
        f"Give these {len(pending)} accounts the Open WebUI role **user**? "
        "Open WebUI then runs its usual approval actions, such as the approval email."
    )
    st.dataframe(
        pending[["contact_email", "organisation"]],
        hide_index=True,
        column_config={"contact_email": "Account email", "organisation": "Organisation"},
    )
    if not st.button("Approve", type="primary"):
        return
    results = []
    with st.spinner("Approving…"):
        for row in pending.itertuples():
            try:
                outcome = approve_pending_user(admin.url, admin.token, row.account_id, row.id).value
            except OpenWebUIUnavailable as error:
                outcome = f"failed: {error}"
            results.append({"Account email": row.contact_email, "Result": outcome})
    st.session_state["approval_results"] = results
    st.session_state["approval_round"] = st.session_state.get("approval_round", 0) + 1
    load_accounts.clear()
    st.rerun()


def show_approval_results() -> None:
    results = st.session_state.pop("approval_results", None)
    if not results:
        return
    approved = sum(result["Result"] == "approved" for result in results)
    if approved == len(results):
        st.success(f"Approved {approved} account(s).")
    else:
        st.warning(f"Approved {approved} of {len(results)} account(s).")
        st.dataframe(pd.DataFrame(results), hide_index=True)


@st.cache_data(ttl=60, show_spinner=False)
def session_user(base_url: str, token: str) -> SessionUser | None:
    # Short TTL: a removed admin loses access within a minute.
    return fetch_session_user(base_url, token)


def require_login() -> AdminSession | None:
    """Admit only Open WebUI administrators, based on their Open WebUI session.

    Returns the session, or None for local use without Open WebUI.
    """

    open_webui_url = os.environ.get("OPENWEBUI_URL", "")
    if not open_webui_url:
        if os.environ.get("DASHBOARD_REQUIRE_LOGIN", "").lower() == "true":
            st.error("Login is required but `OPENWEBUI_URL` is not configured.")
            st.stop()
        return None  # Local use without login.

    login_url = os.environ.get("OPENWEBUI_LOGIN_URL", "/auth")
    token = st.context.cookies.get(SESSION_COOKIE) or ""
    try:
        user = session_user(open_webui_url, token)
    except OpenWebUIUnavailable as error:
        st.error(f"Could not check your Open WebUI session: {error}")
        st.stop()

    if user is None:
        st.write("Sign in to Open WebUI as an administrator, then reload this page.")
        st.link_button("Sign in to Open WebUI", login_url, type="primary")
        st.stop()
    if not user.is_admin:
        st.error(f"{user.email or 'This account'} is not an Open WebUI administrator.")
        st.stop()

    st.sidebar.caption(f"Signed in to Open WebUI as {user.email}")
    return AdminSession(url=open_webui_url, token=token)


def main() -> None:
    st.set_page_config(page_title="Whale Auth Tools – submissions", layout="wide")
    st.title("Questionnaire submissions")
    admin = require_login()

    source, location, token, limit = sidebar_source()
    if source == "api" and not token:
        st.info("Enter an API token in the sidebar or set `WHALE_AUTH_API_TOKEN`.")
        st.stop()
    try:
        frame = load_submissions(source, location, token, limit)
    except (httpx.HTTPError, FileNotFoundError) as error:
        st.error(f"Could not load submissions: {error}")
        st.stop()

    if frame.empty:
        st.info("No submissions yet.")
        st.stop()
    if len(frame) >= limit:
        st.warning(f"Showing the newest {limit} submissions only; older ones are not loaded.")

    if admin is not None:
        try:
            accounts = load_accounts(admin.url, admin.token)
        except OpenWebUIUnavailable as error:
            st.warning(f"Could not load Open WebUI accounts, so approval is unavailable: {error}")
            accounts = None
            admin = None  # Statuses are unknown, so nothing can be approved.
        frame = with_account_status(frame, accounts)

    filtered = apply_filters(frame)
    st.caption(f"{len(filtered)} of {len(frame)} loaded submissions match the filters.")
    if filtered.empty:
        st.stop()

    overview, table = st.tabs(["Overview", "Submissions"])
    with overview:
        render_overview(filtered)
    with table:
        render_table(filtered, admin)


if __name__ == "__main__":
    main()
