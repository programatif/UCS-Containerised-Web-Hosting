# do not run this
from models import DB, user

new_user = user(username="Bob")
new_user.setpassword("BobIsCool")

DB.session.add(new_user)
DB.session.commit()