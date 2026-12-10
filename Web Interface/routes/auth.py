from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user
from functools import wraps



auth_bp = Blueprint("auth", __name__)
current_user = {}
current_user["is_authenticated"] = False

@auth_bp.route("/")
def index():
    return "auth"

def login_required(func):
    @wraps(func)
    def inner(*args, **kwargs):
        # Check if session exists for user
        if not (session.get('user_id', None)):
            flash('No user logged in', 'error')
            return redirect(url_for("auth.login"))
        
        # Validates session against database
        checkuser = user.query.filter_by(ID = session['user_id']).first()
        if (session['user_id'] != checkuser.ID) or (session['user_name'] != checkuser.username) or (session['user_role'] != checkuser.roleID):
            flash('Corrupt session data.', 'error')
            return redirect(url_for("auth.login"))
        return func(*args, **kwargs)
    return inner

@auth_bp.route("/login", methods=["POST", "GET"])
def login():
    # login form handling
    if request.method == "POST":
        username = request.form.get("username", None)
        password = request.form.get("password", None)
        
        checkuser = user.query.filter_by(username = username).first()
        if checkuser:
            if checkuser.checkpassword(password):
                session['user_id'] = checkuser.ID
                session['user_name'] = username
                session['user_role'] = checkuser.roleID
                session['user_role_name'] = checkuser.role.RoleName
                session['user_role_admin'] = checkuser.role.IsAdmin
                session['user_role_dev'] = checkuser.role.IsDev
                session['user_role_maxContainers'] = checkuser.role.MaxContainers
                return redirect(url_for("containers.dashboard")) # success, sends logged in user to their dashboard
            else:
                flash("invalid password")
        else:
            flash("user not found")
        return render_template("login.html", current_user = current_user)
    if request.method == "GET":
        return render_template("login.html", current_user = current_user)

@auth_bp.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("auth.login")) # returns user to login page as they're now logged out

@auth_bp.route("/change_password", methods=["POST", "GET"])
@login_required
def change_password():
    if request.method == "GET":
        return render_template("change_password.html")
    if request.method == "POST":
        if not (session.get('user_id', None)):
            flash('No user logged in')
            return redirect(url_for("auth.login"))
        oldpass = request.form.get("current_password", None)
        newpass = request.form.get("new_password", None)
        reppass = request.form.get("repeat_password", None)
        
        checkuser = user.query.filter_by(username = session['user_name']).first()
        
        if not checkuser.checkpassword(oldpass):
            flash('Invalid Password')
            return redirect(url_for("auth.login"))
        
        if newpass != reppass:
            flash('New passwords do not match')
            return redirect(url_for("auth.change_password"))
        else:
            checkuser.setpassword(newpass)
            DB.session.commit()
        
        flash("Password changed successfully!")
        return redirect(url_for("auth.change_password"))