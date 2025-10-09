from flask import Flask, jsonify, render_template, request, redirect, session, url_for, flash
import mysql.connector
from mysql.connector import Error
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime

app = Flask(__name__, template_folder="templates")
app.secret_key = "yoursecretkey"

DB_CONFIG = {
    "host": "localhost",
    "user": "root",
    "password": "",
    "database": "parkingdb"
}

def get_db_conn():
    return mysql.connector.connect(**DB_CONFIG)

# ---------------- API ----------------
@app.route("/api/parking_status")
def parking_status():
    conn = get_db_conn()
    cur = conn.cursor(dictionary=True)
    cur.execute("SELECT slot_index, occupied, count_value, updated_at FROM parking_status ORDER BY slot_index")
    rows = cur.fetchall()
    cur.close()
    conn.close()
    return jsonify(rows)

@app.route('/api/reserve_slot/<int:slot_index>', methods=['POST'])
def reserve_slot(slot_index):
    try:
        conn = get_db_conn()
        cur = conn.cursor(dictionary=True)
        
        # เช็คว่าช่องว่างหรือไม่
        cur.execute("SELECT occupied FROM parking_status WHERE slot_index = %s", (slot_index,))
        slot = cur.fetchone()
        
        if not slot:
            return jsonify({'success': False, 'message': 'ไม่พบช่องจอดนี้'})
        
        if slot['occupied']:
            return jsonify({'success': False, 'message': 'ช่องนี้ไม่ว่างแล้ว'})
        
        # อัปเดทสถานะเป็นเต็ม
        cur.execute(
            "UPDATE parking_status SET occupied = 1, updated_at = NOW() WHERE slot_index = %s",
            (slot_index,)
        )
        conn.commit()
        cur.close()
        conn.close()
        
        return jsonify({'success': True, 'message': 'จองสำเร็จ'})
    except Exception as e:
        return jsonify({'success': False, 'message': str(e)})

# ---------------- REGISTER ----------------
@app.route('/register', methods=['GET','POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        role = request.form.get('role', 'user')

        if not username or not password:
            flash("กรุณากรอกชื่อผู้ใช้และรหัสผ่าน", "error")
            return render_template('register.html')

        hashed = generate_password_hash(password)
        conn = get_db_conn()
        cursor = conn.cursor()
        try:
            cursor.execute(
                "INSERT INTO user (username, password, role) VALUES (%s, %s, %s)",
                (username, hashed, role)
            )
            conn.commit()
            flash("สมัครสมาชิกสำเร็จ! กรุณาเข้าสู่ระบบ", "success")
            return redirect(url_for('login'))
        except Error as e:
            if getattr(e, 'errno', None) == 1062:
                flash("ชื่อผู้ใช้นี้มีอยู่แล้ว!", "error")
            else:
                flash(f"เกิดข้อผิดพลาด: {e}", "error")
        finally:
            cursor.close()
            conn.close()
    return render_template('register.html')

# ---------------- LOGIN ----------------
@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if not username or not password:
            flash("กรุณากรอกชื่อผู้ใช้และรหัสผ่าน", "error")
            return render_template('login.html')

        conn = get_db_conn()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM user WHERE username=%s", (username,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user and check_password_hash(user['password'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            session['role'] = user['role']

            if user['role'] == 'admin':
                flash(f"ยินดีต้อนรับ Admin {user['username']}!", "success")
                return redirect(url_for('admin_dashboard'))
            else:
                flash(f"ยินดีต้อนรับ {user['username']}!", "success")
                return redirect(url_for('user_dashboard'))
        else:
            flash("ชื่อผู้ใช้หรือรหัสผ่านไม่ถูกต้อง!", "error")

    return render_template('login.html')

# ---------------- USER DASHBOARD ----------------
@app.route('/dashboard')
def user_dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if session['role'] != 'user':
        return redirect(url_for('admin_dashboard'))

    conn = get_db_conn()
    cur = conn.cursor(dictionary=True)
    
    # ดึงข้อมูลรถทั้งหมด
    cur.execute("SELECT car_id as id, license_plate as plate_number, model, color, status FROM cars")
    cars = cur.fetchall()
    
    # ดึงประวัติการเช่าของผู้ใช้คนนี้
    cur.execute("""
        SELECT r.*, c.license_plate as plate_number, c.model, u.username
        FROM rentals r
        JOIN cars c ON r.car_id = c.car_id
        JOIN user u ON r.user_id = u.id
        WHERE r.user_id = %s
        ORDER BY r.created_at DESC
    """, (session['user_id'],))
    rentals = cur.fetchall()
    
    cur.close()
    conn.close()

    return render_template('dashboard.html', cars=cars, rentals=rentals)

# ---------------- RESERVE CAR ----------------
@app.route('/reserve/<int:car_id>', methods=['POST'])
def reserve_car(car_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        # เช็คว่ารถว่างหรือไม่
        cur.execute("SELECT status FROM cars WHERE car_id = %s", (car_id,))
        car = cur.fetchone()
        
        if not car or car[0] != 'Available':
            flash("ไม่สามารถจองรถคันนี้ได้", "error")
            return redirect(url_for('user_dashboard'))
        
        # อัปเดทสถานะรถเป็น Reserved
        cur.execute("UPDATE cars SET status = 'Reserved' WHERE car_id = %s", (car_id,))
        
        # บันทึกการจอง
        cur.execute("""
            INSERT INTO rentals (user_id, car_id, start_time, status)
            VALUES (%s, %s, NOW(), 'Reserved')
        """, (session['user_id'], car_id))
        
        conn.commit()
        flash("จองรถสำเร็จ!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('user_dashboard'))

# ---------------- START USING CAR ----------------
@app.route('/start/<int:car_id>', methods=['POST'])
def start_car(car_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        # อัปเดทสถานะรถเป็น Occupied
        cur.execute("UPDATE cars SET status = 'Occupied' WHERE car_id = %s", (car_id,))
        
        # อัปเดทการเช่า
        cur.execute("""
            UPDATE rentals 
            SET status = 'Ongoing', actual_start = NOW()
            WHERE car_id = %s AND user_id = %s AND status = 'Reserved'
        """, (car_id, session['user_id']))
        
        conn.commit()
        flash("เริ่มใช้งานรถสำเร็จ!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('user_dashboard'))

# ---------------- RETURN CAR ----------------
@app.route('/return/<int:car_id>', methods=['POST'])
def return_car(car_id):
    if 'user_id' not in session:
        return redirect(url_for('login'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        # อัปเดทสถานะรถเป็น Returning
        cur.execute("UPDATE cars SET status = 'Returning' WHERE car_id = %s", (car_id,))
        
        # อัปเดทการเช่า
        cur.execute("""
            UPDATE rentals 
            SET status = 'Returning', end_time = NOW()
            WHERE car_id = %s AND user_id = %s AND status = 'Ongoing'
        """, (car_id, session['user_id']))
        
        conn.commit()
        flash("แจ้งคืนรถสำเร็จ! รอ Admin ยืนยัน", "success")
    except Exception as e:
        conn.rollback()
        flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('user_dashboard'))

# ---------------- ADMIN DASHBOARD ----------------
@app.route("/admin")
def admin_dashboard():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if session['role'] != 'admin':
        flash("คุณไม่มีสิทธิ์เข้าถึงหน้านี้", "error")
        return redirect(url_for('user_dashboard'))

    conn = get_db_conn()
    cur = conn.cursor(dictionary=True)
    
    # ดึงข้อมูลรถทั้งหมด
    cur.execute("SELECT car_id as id, license_plate as plate_number, model, color, status FROM cars")
    cars = cur.fetchall()
    
    # ดึงประวัติการเช่าทั้งหมด
    cur.execute("""
        SELECT r.*, c.license_plate as plate_number, u.username
        FROM rentals r
        JOIN cars c ON r.car_id = c.car_id
        JOIN user u ON r.user_id = u.id
        ORDER BY r.created_at DESC
    """)
    rentals = cur.fetchall()
    
    cur.close()
    conn.close()
    
    return render_template("admin.html", cars=cars, rentals=rentals)

# ---------------- ADMIN: ADD CAR ----------------
@app.route('/admin/add_car', methods=['POST'])
def add_car():
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    license_plate = request.form.get('license_plate', '').strip()
    model = request.form.get('model', '').strip()
    color = request.form.get('color', '').strip()
    
    if not license_plate:
        flash("กรุณากรอกทะเบียนรถ", "error")
        return redirect(url_for('admin_dashboard'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        cur.execute("""
            INSERT INTO cars (license_plate, model, color, status)
            VALUES (%s, %s, %s, 'Available')
        """, (license_plate, model, color))
        conn.commit()
        flash(f"เพิ่มรถ {license_plate} สำเร็จ!", "success")
    except Error as e:
        conn.rollback()
        if getattr(e, 'errno', None) == 1062:
            flash("ทะเบียนรถนี้มีอยู่แล้ว!", "error")
        else:
            flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('admin_dashboard'))

# ---------------- ADMIN: CONFIRM RETURN ----------------
@app.route('/admin/confirm_return/<int:car_id>', methods=['POST'])
def confirm_return(car_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        # อัปเดทสถานะรถเป็น Available
        cur.execute("UPDATE cars SET status = 'Available' WHERE car_id = %s", (car_id,))
        
        # อัปเดทการเช่าเป็น Completed
        cur.execute("""
            UPDATE rentals 
            SET status = 'Completed', actual_end = NOW()
            WHERE car_id = %s AND status = 'Returning'
        """, (car_id,))
        
        conn.commit()
        flash("ยืนยันการคืนรถสำเร็จ!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('admin_dashboard'))

# ---------------- ADMIN: DELETE CAR ----------------
@app.route('/admin/delete_car/<int:car_id>', methods=['POST'])
def delete_car(car_id):
    if 'user_id' not in session or session['role'] != 'admin':
        return redirect(url_for('login'))
    
    conn = get_db_conn()
    cur = conn.cursor()
    try:
        # เช็คว่ารถกำลังถูกใช้งานหรือไม่
        cur.execute("SELECT status FROM cars WHERE car_id = %s", (car_id,))
        car = cur.fetchone()
        
        if car and car[0] != 'Available':
            flash("ไม่สามารถลบรถที่กำลังถูกใช้งานได้", "error")
            return redirect(url_for('admin_dashboard'))
        
        cur.execute("DELETE FROM cars WHERE car_id = %s", (car_id,))
        conn.commit()
        flash("ลบรถสำเร็จ!", "success")
    except Exception as e:
        conn.rollback()
        flash(f"เกิดข้อผิดพลาด: {e}", "error")
    finally:
        cur.close()
        conn.close()
    
    return redirect(url_for('admin_dashboard'))

# ---------------- INDEX (หน้า Parking Status) ----------------
@app.route("/index")
def index():
    return render_template("index.html")

# ---------------- LOGOUT ----------------
@app.route('/logout')
def logout():
    session.clear()
    flash("ออกจากระบบสำเร็จ!", "info")
    return redirect(url_for('login'))

# ---------------- ROOT PATH ----------------
@app.route("/")
def home():
    if 'user_id' not in session:
        return redirect(url_for('login'))
    if session['role'] == 'admin':
        return redirect(url_for('admin_dashboard'))
    else:
        return redirect(url_for('user_dashboard'))

# ---------------- MAIN ----------------
if __name__ == "__main__":
    app.run(debug=True)