from flask import Flask, render_template, request, redirect,flash,session,Response
import mysql.connector
import os
from dotenv import load_dotenv
from werkzeug.security import check_password_hash
from functools import wraps
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address
import csv
import io

def export_csv(headers, rows, filename):
    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(headers)
    writer.writerows(rows)
    return Response(
        output.getvalue(),
        mimetype='text/csv',
        headers={"Content-Disposition": f"attachment;filename={filename}"}
    )

load_dotenv()

app = Flask(__name__)
app.config['SESSION_COOKIE_HTTPONLY'] = True
app.config['SESSION_COOKIE_SAMESITE'] = 'Lax'
# Only enforce secure cookies if you are in production (HTTPS)
app.config['SESSION_COOKIE_SECURE'] = os.environ.get('FLASK_ENV') == 'production'
app.secret_key=os.environ.get("SECRET_KEY")
csrf = CSRFProtect(app)
limiter = Limiter(
    get_remote_address,
    app=app,
    default_limits=["200 per day", "50 per hour"],
    storage_uri="memory://"
)
def get_db_connection():
    return mysql.connector.connect(
        host="localhost",
        user=os.environ.get('DB_USER'),
        password=os.environ.get('DB_PASSWORD'),
        database="glowmax"
    )

def login_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'user_id' not in session:
            flash("Authentication required. Please log in.", "error")
            return redirect('/login')
        return f(*args, **kwargs)
    return decorated_function

@app.route('/login', methods=['GET', 'POST'])
@limiter.limit("5 per minute",methods=["POST"])
def login():
    if request.method == 'POST':
        username = request.form['username']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT id, username, password_hash FROM users WHERE username = %s", (username,))
        user = cursor.fetchone()
        cursor.close()
        conn.close()

        if user and check_password_hash(user['password_hash'], password):
            session['user_id'] = user['id']
            session['username'] = user['username']
            flash("Welcome back.", "success")
            return redirect('/dashboard')
        else:
            flash("Invalid username or password.", "error")
            return redirect('/login')

    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear()
    flash("You have been logged out.", "success")
    return redirect('/login')

def auto_lapse_old_potentials():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        UPDATE deal
        SET status = 'lapsed_rejected'
        WHERE status = 'potential'
          AND date_visited < NOW() - INTERVAL 3 MONTH
    """)
    conn.commit()
    cursor.close()
    conn.close()

@app.route('/dashboard')
@login_required
def dashboard():
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute("SELECT COUNT(*) FROM deal WHERE status='potential'")
    potential_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM deal WHERE status='active'")
    active_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM deal WHERE status='lapsed_rejected'")
    lapsed_count = cursor.fetchone()[0]

    cursor.execute("SELECT COUNT(*) FROM deal WHERE status='closed'")
    closed_count = cursor.fetchone()[0]

    cursor.execute("SELECT COALESCE(SUM(investment_amount),0) FROM deal WHERE status='active'")
    total_active_investment = cursor.fetchone()[0]

    cursor.execute("""
        SELECT COUNT(*) FROM deal
        WHERE status='active' AND DATEDIFF(end_date, CURDATE()) <= 15
    """)
    attention_count = cursor.fetchone()[0]

    cursor.close()
    conn.close()
    return render_template('dashboard.html',
        potential_count=potential_count, active_count=active_count,
        lapsed_count=lapsed_count, closed_count=closed_count,
        total_active_investment=total_active_investment, attention_count=attention_count)

@app.route('/')
@login_required
def home():
    auto_lapse_old_potentials()
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deal_id, client.name, phone_number, investment_amount, percentage_offered,duration,account_type,reference_name,filer,date_visited FROM deal JOIN client ON deal.client_id = client.client_id WHERE status = 'potential'")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('form.html', clients=rows)

@app.route('/add', methods=['POST'])
@login_required
def add_client():
    name = request.form['name']
    phone_number = request.form['phone_number']
    investment_amount = request.form['investment_amount']
    percentage_offered = request.form['percentage_offered']
    duration = request.form['duration']
    filer = request.form['filer']
    account_type = request.form['account_type']
    reference_name = request.form['reference_name']

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO client
            (name, phone_number, reference_name, filer)
            VALUES (%s, %s, %s, %s)
        """, (name,phone_number,reference_name,filer))

        new_client_id = cursor.lastrowid

        cursor.execute("""
            INSERT INTO deal
            (client_id, investment_amount, percentage_offered, duration, account_type)
            VALUES (%s, %s, %s, %s, %s)
        """, (new_client_id,investment_amount,percentage_offered,duration,account_type))

        conn.commit()
        flash("Client added successfully","success")
    except mysql.connector.IntegrityError as err:
        conn.rollback()
        app.logger.error(err)
        flash("This phone number already exists.", "error")
    except mysql.connector.Error as err:
        conn.rollback()
        app.logger.error(err)
        flash("Invalid input","error")
    finally:
        cursor.close()
        conn.close()

    return redirect('/')

@app.route('/accept/<int:deal_id>',methods=['POST'])
@login_required
def accept(deal_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        "UPDATE deal SET status = 'active' WHERE deal_id = %s",
        (deal_id,)
    )

    conn.commit()
    cursor.close()
    conn.close()

    return redirect(f'/edit/{deal_id}')

@app.route('/reject/<int:deal_id>',methods=['POST'])
@login_required
def reject(deal_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    cursor.execute(
        "UPDATE deal SET status = 'lapsed_rejected' WHERE deal_id = %s",
        (deal_id,)
    )

    conn.commit()
    cursor.close()
    conn.close()

    return redirect('/')


@app.route('/edit/<int:deal_id>', methods=['GET', 'POST'])
@login_required
def edit_deal(deal_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        try:
            name = request.form['name']
            phone_number = request.form['phone_number']
            investment_amount = request.form['investment_amount']
            deal_percent = request.form['deal_percent']
            register_number = request.form['register_number']
            bank = request.form['bank']
            account_number= request.form['account_number']
            guarantor = request.form['guarantor']
            check_book_received = request.form['check_book_received']
            atm_card=request.form['atm_card']
            start_date = request.form['start_date'] or None
            end_date = request.form['end_date'] or None
            meeting_summary = request.form['meeting_summary'] or None
            # 1. Update the client table fields
            cursor.execute("""
                UPDATE client JOIN deal ON client.client_id = deal.client_id
                SET client.name = %s, client.phone_number = %s
                WHERE deal.deal_id = %s
            """, (name, phone_number, deal_id))

            # 2. Update the deal table fields
            cursor.execute("""
                UPDATE deal 
                SET investment_amount = %s, deal_percent = %s, register_number = %s, bank=%s,account_number=%s,guarantor=%s,check_book_received = %s,atm_card=%s,
                start_date = %s, end_date = %s,meeting_summary=%s
                WHERE deal_id = %s
            """, (investment_amount, deal_percent, register_number,bank,account_number,guarantor,check_book_received,atm_card, start_date, end_date,meeting_summary, deal_id))

            conn.commit()
            flash("Client details updated successfully","success")
            return redirect('/active')
        except mysql.connector.IntegrityError as err:
            conn.rollback()
            app.logger.error(err)
            flash("This phone number already exists.", "error")
            return redirect(f'/edit/{deal_id}')
        except mysql.connector.Error as err:
            conn.rollback()
            app.logger.error(err)
            flash("Invalid input","error")
            return redirect(f'/edit/{deal_id}')
        finally:
            cursor.close()
            conn.close()
        return redirect('/active')

    # GET: Fetch existing data to pre-fill the form
    try:
        cursor.execute("""
            SELECT deal.deal_id, client.name, phone_number, investment_amount, deal_percent,
                register_number, bank,account_number,guarantor,check_book_received,atm_card, start_date, end_date,meeting_summary
                FROM deal JOIN client ON deal.client_id = client.client_id
                WHERE deal.deal_id = %s
            """, (deal_id,))
        deal = cursor.fetchone()
        # FIX: Fetch investor_list so it's defined for the template!
        cursor.execute("SELECT investor_id, name FROM investor")
        investor_list = cursor.fetchall()
    except mysql.connector.Error as err:
        app.logger.error(err)
        flash("Error loading record", "error")
        return redirect('/active')
    finally:
        cursor.close()
        conn.close()
    if not deal:
        flash("Record not found.", "error")
        return redirect('/active')
    return render_template('edit.html', deal=deal, investor_list=investor_list)

@app.route('/active')
@login_required
def active():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT deal_id, client.name, phone_number, investment_amount, deal_percent,
               register_number, bank,account_number,guarantor, check_book_received,atm_card, start_date,end_date,DATEDIFF(end_date,CURDATE())
        FROM deal JOIN client ON deal.client_id = client.client_id
        WHERE status = 'active'
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('active.html', clients=rows)

@app.route('/deal/<int:deal_id>')
@login_required
def client_detail(deal_id):
    conn=get_db_connection()
    cursor=conn.cursor()
    try:
        cursor.execute("""
        SELECT deal.deal_id, client.name, phone_number, investment_amount, deal_percent,
        register_number, bank, account_number, guarantor, check_book_received, atm_card, 
        start_date, end_date, meeting_summary, duration, account_type, reference_name, filer, status
        FROM deal JOIN client ON deal.client_id = client.client_id WHERE deal.deal_id=%s   
        """,(deal_id,))
        deal=cursor.fetchone()
    except mysql.connector.Error as err:
        app.logger.error(err)
        flash("Error loading client's details","error")
        return redirect('/active')
    finally:
        cursor.close()
        conn.close()
    if not deal:
        flash("Client not found","error")
        return redirect('/active')
    return render_template('detail.html',deal=deal)

@app.route('/lapsed_rejected')
@login_required
def lapsed_rejected():
    auto_lapse_old_potentials()
    conn=get_db_connection()
    cursor=conn.cursor()
    cursor.execute("""
    SELECT deal_id,client.name,phone_number,investment_amount,percentage_offered,duration,account_type,reference_name,filer,date_visited  FROM deal JOIN client ON deal.client_id = client.client_id WHERE status='lapsed_rejected'
    """)
    rows=cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('lapsed_rejected.html',clients=rows)


@app.route('/close/<int:deal_id>',methods=['POST'])
@login_required
def close_deal(deal_id):
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE deal SET status = 'closed' WHERE deal_id = %s",
        (deal_id,)
    )
    conn.commit()
    cursor.close()
    conn.close()
    return redirect('/active')

@app.route('/investors', methods=['GET', 'POST'])
@login_required
def investors():
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        name = request.form.get('name')
        phone = request.form.get('phone_number')

        if not name or not phone:
            flash('Name and phone number are required.', 'error')
        else:
            try:
                cursor.execute("INSERT INTO investor (name, phone_number) VALUES (%s, %s)", (name, phone))
                conn.commit()
                flash('Investor added successfully!', 'success')
            except mysql.connector.Error as err:
                conn.rollback()
                app.logger.error(err)
                flash('Database error, please check your entries.', 'error')

    cursor.execute("SELECT investor_id, name, phone_number FROM investor")
    investors_list = cursor.fetchall()

    cursor.execute("""
        SELECT investor.name, investor.phone_number, client.name,deal_investor.investment_amount,
               deal_investor.deal_percent, deal_investor.paid_back, deal_investor.paid_date,
               deal_investor.total_amount_given, deal_investor.deal_id, deal_investor.investor_id
        FROM deal_investor
        JOIN investor ON deal_investor.investor_id = investor.investor_id
        JOIN deal ON deal_investor.deal_id = deal.deal_id
        JOIN client ON deal.client_id = client.client_id
    """)
    deal_rows = cursor.fetchall()

    cursor.execute("""
        SELECT deal.deal_id, client.name
        FROM deal JOIN client ON deal.client_id = client.client_id
        WHERE deal.status = 'active'
    """)
    active_deals = cursor.fetchall()

    cursor.close()
    conn.close()
    return render_template('investors.html', investors=investors_list, deal_rows=deal_rows, active_deals=active_deals)

@app.route('/fund_deal', methods=['POST'])
@login_required
def fund_deal():
    investor_id = request.form['investor_id']
    deal_id = request.form['deal_id']
    investment_amount = request.form['investment_amount']
    deal_percent = request.form['deal_percent']

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("""
            INSERT INTO deal_investor (deal_id, investor_id, investment_amount, deal_percent)
            VALUES (%s, %s, %s, %s)
        """, (deal_id, investor_id, investment_amount, deal_percent))
        conn.commit()
        flash("Investor funded this deal.", "success")
    except mysql.connector.Error as err:
        conn.rollback()
        app.logger.error(err)
        flash("Could not add this funding record.", "error")
    finally:
        cursor.close()
        conn.close()
    return redirect('/investors')

@app.route('/edit_investor_deal/<int:deal_id>/<int:investor_id>', methods=['GET', 'POST'])
@login_required
def edit_investor_deal(deal_id, investor_id):
    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        investment_amount = request.form['investment_amount']
        deal_percent = request.form['deal_percent']
        paid_back = 1 if request.form.get('paid_back') else 0
        paid_date = request.form['paid_date'] or None
        total_amount_given = request.form['total_amount_given'] or None
        try:
            cursor.execute("""
                UPDATE deal_investor
                SET investment_amount=%s, deal_percent=%s, paid_back=%s, paid_date=%s, total_amount_given=%s
                WHERE deal_id=%s AND investor_id=%s
            """, (investment_amount, deal_percent, paid_back, paid_date, total_amount_given, deal_id, investor_id))
            conn.commit()
            flash("Updated successfully.", "success")
        except mysql.connector.Error as err:
            conn.rollback()
            app.logger.error(err)
            flash("Invalid input.", "error")
        finally:
            cursor.close()
            conn.close()
        return redirect('/investors')

    cursor.execute("""
        SELECT deal_investor.investment_amount, deal_investor.deal_percent, deal_investor.paid_back,
               deal_investor.paid_date, deal_investor.total_amount_given, investor.name
        FROM deal_investor JOIN investor ON deal_investor.investor_id = investor.investor_id
        WHERE deal_investor.deal_id=%s AND deal_investor.investor_id=%s
    """, (deal_id, investor_id))
    row = cursor.fetchone()
    cursor.close()
    conn.close()
    if not row:
        flash("Record not found.", "error")
        return redirect('/investors')
    return render_template('edit_investor_deal.html', row=row, deal_id=deal_id, investor_id=investor_id)


@app.route('/closed')
@login_required
def closed():
    conn=get_db_connection()
    cursor=conn.cursor()
    cursor.execute("""
    SELECT deal_id, client.name, register_number, investment_amount, deal_percent, 
       duration, reference_name, filer, net_total_charges, start_date, end_date  
       FROM deal JOIN client ON deal.client_id = client.client_id 
       WHERE status='closed'
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return render_template('closed.html', clients=rows)
#These all for downloading tables

@app.route('/export/potential')
@login_required
def export_potential():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deal_id, client.name, phone_number, investment_amount, percentage_offered,duration,account_type,reference_name,filer,date_visited FROM deal JOIN client ON deal.client_id = client.client_id WHERE status = 'potential'")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    headers = ['ID','Name','Phone','Investment','% Offered','Duration','Account Type','Reference','Filer','Date Visited']
    return export_csv(headers, rows, 'potential_clients.csv')

@app.route('/export/active')
@login_required
def export_active():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT deal_id, client.name, phone_number, investment_amount, deal_percent,
               register_number, bank, account_number, guarantor, check_book_received, atm_card, start_date, end_date
        FROM deal JOIN client ON deal.client_id = client.client_id
        WHERE status = 'active'
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    headers = ['ID','Name','Phone','Investment','%','Register No','Bank','Account No','Guarantor','Cheque Book','ATM Card','Start Date','End Date']
    return export_csv(headers, rows, 'active_deals.csv')

@app.route('/export/lapsed_rejected')
@login_required
def export_lapsed_rejected():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT deal_id,client.name,phone_number,investment_amount,percentage_offered,duration,account_type,reference_name,filer,date_visited FROM deal JOIN client ON deal.client_id = client.client_id WHERE status='lapsed_rejected'")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    headers = ['ID','Name','Phone','Investment','% Offered','Duration','Account Type','Reference','Filer','Date Visited']
    return export_csv(headers, rows, 'lapsed_rejected.csv')

@app.route('/export/closed')
@login_required
def export_closed():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT deal_id, client.name, register_number, investment_amount, deal_percent, 
               duration, reference_name, filer, net_total_charges, start_date, end_date  
        FROM deal JOIN client ON deal.client_id = client.client_id WHERE status='closed'
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    headers = ['ID','Name','Register No','Investment','%','Duration','Reference','Filer','Total Charges','Start Date','End Date']
    return export_csv(headers, rows, 'completed_deals.csv')

@app.route('/export/investors')
@login_required
def export_investor():
    conn = get_db_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT investor.name, investor.phone_number, deal_investor.investment_amount,
               deal_investor.deal_percent, deal_investor.paid_back, deal_investor.paid_date, deal_investor.total_amount_given
        FROM deal_investor JOIN investor ON deal_investor.investor_id = investor.investor_id
    """)
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    headers = ['Name','Phone','Investment','%','Paid Back','Paid Date','Total Given']
    return export_csv(headers, rows, 'investor_deals.csv')

#End of downloading code

if __name__ == '__main__':
    app.run(debug=False)