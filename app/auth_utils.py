"""Login and user type checks, shared by the main app and every page.

Streamlit can open a file in pages/ without running the main app first (when
someone goes straight to a page's address after the app restarts), so each page
has to check for itself. Call require_user right after connecting to Supabase,
before any data is loaded:

    db = st.connection("supabase", type=SupabaseConnection)
    current_user = require_user(db, STAFF)
"""

import streamlit as st

# User types, as written in the users table
STAFF = ("Administrator", "Coach")
EVERYONE = STAFF + ("Player",)


def get_current_user(db):
    """The logged-in person's row in the users table, or None if logged out or not listed."""
    if not st.user.is_logged_in or not st.user.get("email"):
        return None
    rows = db.client.table("users").select("*").eq("email", st.user.email).limit(1).execute().data
    return rows[0] if rows else None


def require_user(db, allowed_types):
    """Return the logged-in user's row, or stop the page if they may not see it."""
    if not st.user.is_logged_in:
        st.write("Please log in to continue.")
        if st.button("Sign in with Google", key="require_user_login"):
            st.login(provider="google")
        st.stop()

    user = get_current_user(db)
    if user is None or user["type"] not in allowed_types:
        if user is None or user["type"] not in EVERYONE:
            st.write("You do not have access to this app. Please contact your coach.")
        else:
            st.write("You do not have access to this page.")
        if st.button("Log out", key="require_user_logout"):
            st.logout()
        st.stop()
    return user
