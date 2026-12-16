from flask import session, sessions
from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash
from config import *

from datetime import datetime
from zoneinfo import ZoneInfo # ensures datetime is correct even if server time is not
tz = ZoneInfo("Europe/London")

DB = SQLAlchemy()



# user tables

class role(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    RoleName = DB.Column(DB.String, nullable = False)
    Users = DB.relationship('user', backref='role')
    MaxContainers = DB.Column(DB.Integer, nullable = False)
    IsAdmin = DB.Column(DB.Boolean, nullable = False)
    IsDev = DB.Column(DB.Boolean, nullable = False)


class user(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    username = DB.Column(DB.String(namemaxlength), unique = True, nullable = False)
    passwordhash = DB.Column(DB.String, nullable = False)
    roleID = DB.Column(DB.Integer, DB.ForeignKey('role.ID'))
    containers = DB.relationship('container', backref='user')
    
    
    def setpassword(self, password):
        self.passwordhash = generate_password_hash(password)
    
    def checkpassword(self, password):
        return check_password_hash(pwhash = self.passwordhash, password = password)


# containers


class container(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    UserID = DB.Column(DB.Integer, DB.ForeignKey('user.ID'))
    Name = DB.Column(DB.String, nullable = False)
    StackType = DB.Column(DB.String, nullable = False)
    Domain = DB.Column(DB.String, nullable = False)
    DateCreated = DB.Column(DB.DateTime, nullable = False)
    DateLastUpdated = DB.Column(DB.DateTime, nullable = False)
    


# logs


class log(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    User = DB.Column(DB.String, nullable = True)
    Severity = DB.Column(DB.String, nullable = False, default="Normal")
    DateTime = DB.Column(DB.DateTime, nullable = False)
    Category = DB.Column(DB.String, nullable = False)
    Description = DB.Column(DB.String, nullable = False)
    
    
    # Constructor
    def __init__(self, LogSeverity, LogCategory, LogDescription):
        try:
            self.User = user.query.filter_by(ID = session['user_id']).first().username
        except:
            self.User = None
        self.Severity = LogSeverity
        self.DateTime = datetime.now(tz) # DateTime now in London / UK
        self.Category = LogCategory
        self.Description = LogDescription