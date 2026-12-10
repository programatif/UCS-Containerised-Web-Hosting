from flask import Flask, render_template, url_for, request, jsonify, redirect, Blueprint, session, sessions
from models import DB, user
from routes.auth import auth_bp
from routes.dashboard import dash_bp

app = Flask(__name__)

app.secret_key = "ksladsfgoDLJKBalkdsgnSGjnglknD"
app.config["SQLALCHEMY_DATABASE_URI"] = "sqlite:///app.db"
DB.init_app(app)


app.register_blueprint(auth_bp, url_prefix = "/auth")
app.register_blueprint(dash_bp, url_prefix = "/dash")




if __name__ == "__main__":
    with app.app_context():
        DB.create_all()
        
    app.run(host='0.0.0.0', port=8000, debug=True) # debug auto refreshes