from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user, log
from functools import wraps
from config import *



auth_bp = Blueprint("accounts", __name__)
current_user = {}
current_user["is_authenticated"] = False

@auth_bp.route("/")
def index():
    return "accounts"

# Validates if user is logged in
def login_required(func):
    @wraps(func)
    def inner(*args, **kwargs):
        calledfrom = func.__name__
        # Check if session exists for user
        checkuser = user.query.filter_by(ID = session.get('user_id')).first()
        if not ((session.get('user_id', None)) or (checkuser)):
            NewLog = log("Low", f"{calledfrom}", f"Attempt to access a restricted endpoint from a user that is not logged in")
            DB.session.add(NewLog)
            DB.session.commit()
            
            flash('No user logged in', 'error')
            return redirect(url_for("accounts.login"))
        
        # Validates session against database
        if (session.get('user_id') != checkuser.ID) or (session['user_name'] != checkuser.username) or (session['user_role'] != checkuser.roleID):
            NewLog = log("Medium", f"{calledfrom}", f"Attempt to access a restricted endpoint from a user with invalid auth cookies. User: '{session.get('user_name', '?')}' | Role: '{session.get('user_role_name', '?')}'")
            DB.session.add(NewLog)
            DB.session.commit()
            flash('Corrupt session data.', 'error')
            return redirect(url_for("accounts.login"))
        return func(*args, **kwargs)
    return inner

# Validates user as admin AND
def admin_required(func):
    @wraps(func)
    def inner(*args, **kwargs):
        calledfrom = func.__name__
        # copy of login_required (to ensure lack of admin is flagged as high severity first and other issues are high severity because it is an admin endpoint being attempted access to)
        # Check if session exists for user
        if not (session.get('user_id', None)):
            NewLog = log("High", f"{calledfrom}", f"Attempt to access an admin endpoint from a user that is not logged in")
            DB.session.add(NewLog)
            DB.session.commit()
            
            flash('No user logged in', 'error')
            return redirect(url_for("accounts.login"))
        
        # Validates session against database
        checkuser = user.query.filter_by(ID = session['user_id']).first()
        if (session['user_id'] != checkuser.ID) or (session['user_name'] != checkuser.username) or (session['user_role'] != checkuser.roleID):
            NewLog = log("High", f"{calledfrom}", f"Attempt to access an admin endpoint from a user with invalid auth cookies. User: '{session.get('user_name', '?')}' | Role: '{session.get('user_role_name', '?')}'")
            DB.session.add(NewLog)
            DB.session.commit()
            flash('Corrupt session data.', 'error')
            return redirect(url_for("accounts.login"))
        # end of copy from login_required
        if checkuser.role.IsAdmin == False:
            NewLog = log("High", f"Admin.{calledfrom}", f"Attempt to access an admin endpoint from a user without admin role. User: '{session.get('user_name', '?')}' | Role: '{session.get('user_role_name', '?')}'")
            DB.session.add(NewLog)
            DB.session.commit()
            flash('Corrupt session data.', 'error')
            return redirect(url_for("accounts.login"))
        return func(*args, **kwargs)
    return inner

@auth_bp.route("/login", methods=["POST", "GET"])
def login():
    # login form handling
    if request.method == "POST":
        username = request.form.get("username", None)
        password = request.form.get("password", None)
        print(username)
        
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
                session['user_name_maxchars'] = namemaxlength
                
                NewLog = log("Normal", "Account", f"Login success for '{username}'")
                DB.session.add(NewLog)
                DB.session.commit()
                
                # if users password is default, get them to change it
                if password == default_password:
                    return redirect(url_for("accounts.change_password"))
                # if password isn't default, go to dashboard
                return redirect(url_for("containers.dashboard")) # success, sends logged in user to their dashboard
            else:
                NewLog = log("Low", "Account", f"Login attempt with wrong password for '{username}'")
                DB.session.add(NewLog)
                DB.session.commit()
        else:
            NewLog = log("Low", "Account", f"Login attempt for non-existent username '{username}'")
            DB.session.add(NewLog)
            DB.session.commit()
        
        flash("invalid username or password", 'error')
        return render_template("login.html", current_user = current_user)
    if request.method == "GET":
        return render_template("login.html", current_user = current_user)

@auth_bp.route("/logout")
def logout():
    
    NewLog = log("Normal", "Account", f"Logout for '{session['user_name']}'")
    DB.session.add(NewLog)
    DB.session.commit()
    
    session.clear()
    return redirect(url_for("accounts.login")) # returns user to login page as they're now logged out

@auth_bp.route("/change_password", methods=["POST", "GET"])
@login_required
def change_password():
    if request.method == "GET":
        return render_template("change_password.html")
    if request.method == "POST":
        oldpass = request.form.get("current_password", None)
        newpass = request.form.get("new_password", None)
        reppass = request.form.get("repeat_password", None)
        
        checkuser = user.query.filter_by(username = session['user_name']).first()
        
        if not checkuser.checkpassword(oldpass):
            DB.session.add(log("Medium", "Account", f"Password change attempt with invalid current password for {session.get('user_name', '?')}"))
            DB.session.commit
            flash('Invalid Password', 'error')
            return redirect(url_for("accounts.change_password"))
        
        if newpass != reppass:
            flash('New passwords do not match', 'error')
            return redirect(url_for("accounts.change_password"))
        else:
            checkuser.setpassword(newpass)
            DB.session.commit()
        
        NewLog = log("Normal", "Account", f"Password changed for '{checkuser.username}'")
        DB.session.add(NewLog)
        DB.session.commit()
        
        flash("Password changed successfully!", 'success')
        return redirect(url_for("accounts.change_password"))