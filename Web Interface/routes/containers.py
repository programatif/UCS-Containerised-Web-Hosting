from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user
from routes.auth import login_required
from config import *
import requests



containers_bp = Blueprint("containers", __name__)
current_user = {}
current_user["is_authenticated"] = True

@containers_bp.route("/dashboard")
@login_required
def dashboard():
    current_user['username'] = session['user_name']
    return render_template("dashboard.html", current_user = current_user)

@containers_bp.route("/<id>/files")
@login_required
def container_files(id: int):
    return id

@containers_bp.route("/<id>/log")
@login_required
def container_log(id: int):
    return id

@containers_bp.route("/create", methods=["POST", "GET"])
@login_required
def container_create():
    if request.method == "GET":
        templates = requests.get(f"{containerdomain}/templates", headers={"X-API-Key": APIkey})
        return render_template("deploy.html", templates = templates)