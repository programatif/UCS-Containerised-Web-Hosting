from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user, log, container
from routes.auth import login_required
from config import *
import requests

from datetime import datetime
from zoneinfo import ZoneInfo # ensures datetime is correct even if server time is not
tz = ZoneInfo("Europe/London")



containers_bp = Blueprint("containers", __name__)
current_user = {}
current_user["is_authenticated"] = True

@containers_bp.route("/dashboard")
@login_required
def dashboard():
    current_user['username'] = session['user_name']
    containers = container.query.filter_by(UserID = session['user_id']).all()
    return render_template("dashboard.html", current_user = current_user, containers = containers)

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
        curr = container.query.filter_by(UserID = session['user_id']).count()
        max = session['user_role_maxContainers']
        if curr >= max:
            flash("You have too many containers and cannot create anymore. Consider deleting one you hoarder.", "error")
            return redirect(url_for("containers.dashboard"))
        templates = requests.get(f"{containerdomain}/templates", headers=APIheader).json()
        return render_template("deploy.html", templates = templates.get("templates"))
    
    if request.method == "POST":
        curr = container.query.filter_by(UserID = session['user_id']).count()
        max = session['user_role_maxContainers']
        if curr >= max:
            flash("You have too many containers and cannot create anymore. Consider deleting one you hoarder.", "error")
            return redirect(url_for("containers.container_create"))
        
        stack_name = request.form.get("stack_name")
        template_name = request.form.get("template")
        result = requests.post(f"{containerdomain}/stacks", headers=APIheader, json={"template":template_name, "stack_name":stack_name})
        responsecode = result.status_code
        response = result.json()
        match str(responsecode):
            case "201": # Success
                domain = response.get("domain")
                newcontainer = container(
                UserID = session['user_id'], Name = stack_name,
                StackType = template_name,
                Domain = domain,
                DateCreated = datetime.now(tz),
                DateLastUpdated = datetime.now(tz))
                
                DB.session.add(newcontainer)
                DB.session.commit()
                
                flash(f"The {template_name} container '{stack_name}' was created successfully!", "success")
                return redirect(url_for("containers.dashboard"))
            case "404": # server not found
                flash("The server was not found, it may be offline for maintenance. Try again later or contact a system admin.", "error")
                return redirect(url_for("containers.container_create"))
            case "408": # no server response
                flash("The server did not respond in time.", "error")
                return redirect(url_for("containers.container_create"))
            case "409": # Name already exists
                flash("A stack with this name already exists.", "error")
                return redirect(url_for("containers.container_create"))
                
            case _:
                flash("An unknown issue occured.", "error")
                return redirect(url_for("containers.container_create"))