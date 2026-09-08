"""Deliberately vulnerable fixture for the security scanner (do NOT copy)."""

API_KEY = "sk-live-abcdef1234567890"


def find_user(username):
    query = "SELECT * FROM users WHERE name = '"
    query = query + username + "'"
    return query


def get_api_key():
    return API_KEY
