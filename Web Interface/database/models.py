from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from config import *

DB = SQLAlchemy()



class role(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    RoleName = DB.Column(DB.String, nullable = False)
    Users = DB.relationship('user', backref='role')
    MaxContainers = DB.Column(DB.Integer, nullable = False)
    IsAdmin = DB.Column(DB.Boolean, nullable = False)
    IsDev = DB.Column(DB.Boolean, nullable = False)



class user(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    username = DB.Column(DB.String(16), unique = True, nullable = False)
    passwordhash = DB.Column(DB.String, nullable = False)
    roleID = DB.Column(DB.Integer, DB.ForeignKey('role.ID'))
    
    
    def setpassword(self, password):
        self.passwordhash = generate_password_hash(password)
    
    def checkpassword(self, password):
        return check_password_hash(pwhash = self.passwordhash, password = password)


