from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions
from database.models import DB, user, role
from routes.auth import auth_bp
from routes.containers import containers_bp
from routes.admin import admin_bp
from config import *

app = Flask(__name__)

app.secret_key = "ksla&£$&dsfgoD3567356L7JKBalk36dsgnSGjnglknD"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///app.db"
DB.init_app(app)


app.register_blueprint(auth_bp, url_prefix = "/accounts")
app.register_blueprint(containers_bp, url_prefix = "/containers")
app.register_blueprint(admin_bp, url_prefix = "/admin")



@app.route("/")
def default():
    return redirect(url_for("containers.dashboard"))





if __name__ == "__main__":
    with app.app_context():
        DB.create_all()

        if not role.query.filter_by(RoleName="developer"):
            dev_role = role(
                RoleName = "developer",
                MaxContainers = 10,
                IsAdmin = True,
                IsDev = True
            )
            DB.session.add(dev_role)
            DB.session.flush()

            dev_user = user (
                username = "dev",
                roleID = dev_role.ID
            )
            dev_user.setpassword("123")

            DB.session.add(dev_user)
            DB.session.commit()
        
    app.run(host='0.0.0.0', port=8000, debug=True) # debug auto refreshes