from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user
from routes.auth import login_required
from config import *



containers_bp = Blueprint("containers", __name__)
current_user = {}
current_user["is_authenticated"] = True

@containers_bp.route("/dashboard")
@login_required
def dashboard():
    current_user['username'] = session['user_name']
    return render_template("dashboard.html", current_user = current_user)

@containers_bp.route("/<id>/files")
def container_files(id: int):
    return id

@containers_bp.route("/<id>/log")
def container_log(id: int):
    return id