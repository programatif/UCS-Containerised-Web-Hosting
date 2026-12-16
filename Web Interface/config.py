# This file stores all configurable properties / values for the program

# default password for new accounts. On login if the password matches this then they are prompted to set their own password.
default_password = "1234567890"

# sets the maximum chars an admin can set for a new user. This is unlikely to change in the lifetime of this program but shrug.
namemaxlength = 32

# The URL address for the container controller APIs
containerdomain = "https://test-backend.flyingemu.work"
APIkey = "12345678901234567890"
APIheader = {"X-API-Key": APIkey, "Content-Type": "application/json"}