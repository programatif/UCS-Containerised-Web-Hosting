# do not run this
from app import app
from models import DB, user

with app.app_context():
    new_user = user(username="Bob2")
    new_user.setpassword("123")

    DB.session.add(new_user)
    DB.session.commit()