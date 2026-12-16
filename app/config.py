import os
from dotenv import load_dotenv

load_dotenv()


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "megah-abadi-dev-key")
    MYSQL_HOST = os.environ.get("MYSQLHOST", "localhost")
    MYSQL_PORT = int(os.environ.get("MYSQLPORT", 3306))
    MYSQL_USER = os.environ.get("MYSQLUSER", "root")
    MYSQL_PASSWORD = os.environ.get("MYSQLPASSWORD", "")
    MYSQL_DB = os.environ.get("MYSQLDATABASE", "")
