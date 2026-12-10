from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user

dash_bp = Blueprint("dash", __name__)
current_user = {}
current_user["is_authenticated"] = True

@dash_bp.route("/dashboard")
def dashboard():
    current_user['username'] = session['user_name']
    return render_template("dashboard.html", current_user = current_user)