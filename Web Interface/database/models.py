from flask_sqlalchemy import SQLAlchemy
from werkzeug.security import generate_password_hash, check_password_hash

DB = SQLAlchemy()



class user(DB.Model):
    ID = DB.Column(DB.Integer, primary_key = True)
    username = DB.Column(DB.String(16), unique = True, nullable = False)
    passwordhash = DB.Column(DB.String, nullable = False)
    role = DB.Column(DB.String, nullable = False, default="Student")
    
    
    def setpassword(self, password):
        self.passwordhash = generate_password_hash(password)
    
    def checkpassword(self, password):
        return check_password_hash(pwhash = self.passwordhash, password = password)