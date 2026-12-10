from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions, flash
from database.models import DB, user

auth_bp = Blueprint("auth", __name__)
current_user = {}
current_user["is_authenticated"] = False

@auth_bp.route("/")
def index():
    return "auth"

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
                session['user_role'] = checkuser.role
                print(checkuser.role)
                return redirect(url_for("dash.dashboard")) # success, sends logged in user to their dashboard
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
    return redirect(url_for("login")) # returns user to login page as they're now logged out

# TODO: is user logged in function, compare session data with database to determine if it is a real user, use function in all pages which need a logged in user, such as dashboard.