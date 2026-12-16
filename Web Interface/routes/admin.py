from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user, role, log
from routes.auth import login_required, admin_required
from config import *



admin_bp = Blueprint("admin", __name__)



# Users

@admin_bp.route("/users")
@admin_required
def view_users():
    allusers = user.query.all()
    allroles = role.query.all()
    return render_template("admin_users.html", users = allusers, roles = allroles, default_password = default_password)

@admin_bp.route("/users/create", methods=["POST"])
@admin_required
def create_user():
    try:
        name_input:str = request.form.get("username")
        role_input:int = request.form.get("role")
        
        if name_input.strip() == '' or name_input == None:
            flash("Username input was blank, idiot", 'error')
            return redirect(url_for("admin.view_users"))
        if len(name_input) > namemaxlength:
            flash(f"Username was too long, must be under {namemaxlength} characters", 'error')
            return redirect(url_for("admin.view_users"))
        
        new_user = user(username = name_input, roleID = role_input)
        new_user.setpassword(default_password) # default password

        DB.session.add(new_user)
        DB.session.commit()
        flash(f"User  '{new_user.username}'  created successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_users"))

@admin_bp.route("/users/edit/<id>", methods=["POST"])
@admin_required
def edit_user(id):
    try:
        name_input = request.form.get("username")
        role_input = request.form.get("role")
        
        edit_user = user.query.filter_by(ID = id).first()
        
        if name_input.strip() == '' or name_input == None:
            flash("Username input was blank, idiot", 'error')
            return redirect(url_for("admin.view_users"))
        
        edit_user.username = name_input
        edit_user.roleID = role_input
        
        DB.session.commit()
        flash(f"User  '{edit_user.username}'  edited successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_users"))

@admin_bp.route("/users/reset/<id>", methods=["POST"])
@admin_required
def reset_password(id):
    try:
        reset_user = user.query.filter_by(ID = id).first()
        reset_user.setpassword(default_password) # default password
        
        DB.session.commit()
        flash(f"Password reset for  '{reset_user.username}'  successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_users"))

@admin_bp.route("/users/delete/<id>", methods=["POST"])
@admin_required
def delete_user(id):
    try:
        delete_user = user.query.filter_by(ID = id).first()
        
        DB.session.delete(delete_user)
        DB.session.commit()
        flash(f"User  '{delete_user.username}'  destroyed successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_users"))


# roles


@admin_bp.route("/roles")
@admin_required
def view_roles():
    allroles = role.query.all()
    return render_template("admin_roles.html", roles = allroles, default_password = default_password)

@admin_bp.route("/roles/create", methods=["POST"])
@admin_required
def create_role():
    try:
        name_input = request.form.get("RoleName")
        max_containers = request.form.get("MaxContainers")
        isAdmin = request.form.get("IsAdmin") == "true"
        isDev = request.form.get("IsDev") == "true"
        
        if name_input.strip() == '' or name_input == None:
            flash("Role name input was blank, idiot", 'error')
            return redirect(url_for("admin.view_roles"))
        
        new_role = role(RoleName = name_input, MaxContainers = max_containers, IsAdmin = isAdmin, IsDev = isDev)

        DB.session.add(new_role)
        DB.session.commit()
        flash(f"Role  '{new_role.RoleName}'  created successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_roles"))

@admin_bp.route("/roles/edit/<id>", methods=["POST"])
@admin_required
def edit_role(id):
    try:
        name_input = request.form.get("RoleName")
        max_containers = request.form.get("MaxContainers")
        isAdmin = request.form.get("IsAdmin") == "true"
        isDev = request.form.get("IsDev") == "true"
        
        edit_role = role.query.filter_by(ID = id).first()
        
        if name_input.strip() == '' or name_input == None:
            flash("Role name input was blank, idiot", 'error')
            return redirect(url_for("admin.view_roles"))
        
        edit_role.RoleName = name_input
        edit_role.MaxContainers = max_containers
        edit_role.IsAdmin = isAdmin
        edit_role.IsDev = isDev
        
        DB.session.commit()
        flash(f"Role  '{edit_role.RoleName}'  edited successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_roles"))

@admin_bp.route("/roles/delete/<id>", methods=["POST"])
@admin_required
def delete_role(id):
    try:
        delete_role = role.query.filter_by(ID = id).first()
        
        DB.session.delete(delete_role)
        DB.session.commit()
        flash(f"Role  '{delete_role.RoleName}'  destroyed successfully!", 'success')
    except Exception as e:
        flash(str(e), 'error')
    return redirect(url_for("admin.view_roles"))


# logs


@admin_bp.route("/logs")
@admin_required
def view_logs():
    all_logs = log.query.all()
    return render_template("admin_logs.html", logs = all_logs)