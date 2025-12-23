from flask import Flask, jsonify, request, render_template, send_from_directory, session, redirect, url_for
import mysql.connector
from mysql.connector import Error
from flask_cors import CORS
from werkzeug.security import generate_password_hash, check_password_hash
import os
import secrets # Used for generating a secret key
import datetime
from datetime import timedelta
import requests # Add this import for making server-side API calls
import json 

app = Flask(__name__)
CORS(app, supports_credentials=True) # supports_credentials=True is needed for sessions

# --- !!! IMPORTANT: Set a Secret Key for Sessions !!! ---
# In a real app, load this from an environment variable, don't hardcode it.
# You can generate one using: python -c 'import secrets; print(secrets.token_hex())'
app.config['SECRET_KEY'] = os.environ.get('FLASK_SECRET_KEY', secrets.token_hex(16)) # Example generation
# --- DATABASE CONFIGURATION ---
db_config = {
    'host': 'localhost',
    'user': 'root',
    'password': 'DbmsProject@2025',  # Your password
    'database': 'food_delivery_db'
}

# --- FUNCTION TO CONNECT TO DB ---
def get_db_connection():
    try:
        conn = mysql.connector.connect(**db_config)
        return conn
    except Error as e:
        print(f"Error connecting to MySQL: {e}")
        return None
def check_ingredient_availability(dish_id, quantity):
    """
    Checks if enough ingredients exist for a given dish and quantity.
    Returns True if available, False otherwise.
    """
    conn = get_db_connection()
    if conn is None:
        print("Stock Check Error: Could not connect to DB")
        return False # Fail safely

    cursor = conn.cursor(dictionary=True)
    try:
        # This query finds the FIRST ingredient that you DON'T have enough of
        query = """
            SELECT i.name
            FROM Dish_Ingredients di
            JOIN Ingredients i ON di.ingredient_id = i.ingredient_id
            WHERE di.dish_id = %s 
              AND i.quantity_in_stock < (di.quantity_required * %s)
            LIMIT 1
        """
        # We pass the dish_id and the quantity of dishes being ordered
        cursor.execute(query, (dish_id, quantity))
        
        insufficient_item = cursor.fetchone()

        if insufficient_item:
            # If we found an item, the check fails
            print(f"Stock check FAILED for dish {dish_id}: Not enough {insufficient_item['name']}")
            return False
        else:
            # If the query returned nothing, all items are available
            print(f"Stock check PASSED for dish {dish_id}.")
            return True

    except Error as e:
        print(f"Error during stock check: {e}")
        return False # Fail safely
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/')
def serve_index():
    return render_template('index.html')

@app.route('/login')
def serve_login():
    return render_template('login.html')

@app.route('/dishes')
def serve_dishes_page():
    """Serves the main dishes page."""
    return render_template('dishes.html') # Assuming you renamed homepage.html back
@app.route('/cart') 
def serve_cart_page():
    """Serves the cart page."""
    # Add login check later if needed using session
    return render_template('cart.html')


# --- API ROUTE FOR REGISTRATION ---
@app.route('/api/register', methods=['POST'])
def register_user():
    data = request.json
    name = data.get('name')
    email = data.get('email')
    password = data.get('password')

    if not name or not email or not password:
        return jsonify({"error": "Missing name, email, or password"}), 400

    hashed_password = generate_password_hash(password)

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor()
    query = "INSERT INTO Users (name, email, password_hash, role) VALUES (%s, %s, %s, 'customer')"

    try:
        cursor.execute(query, (name, email, hashed_password))
        conn.commit()
        return jsonify({"success": True, "message": "User created successfully"}), 201

    except mysql.connector.Error as err:
        conn.rollback()
        if err.errno == 1062: # Duplicate entry
            return jsonify({"error": "An account with this email already exists"}), 409
        else:
            return jsonify({"error": f"Database error: {err}"}), 500
    finally:
        cursor.close()
        conn.close()
    

# --- API ROUTE FOR LOGIN ---
@app.route('/api/login', methods=['POST'])
def login_user():
    data = request.json
    email = data.get('email')
    password = data.get('password')
    if not email or not password: 
        return jsonify({"error": "Missing email or password"}), 400
    
    conn = get_db_connection()
    if conn is None: 
        return jsonify({"error": "DB connection failed"}), 500
    
    cursor = conn.cursor(dictionary=True)
    query = "SELECT user_id, name, email, password_hash, role FROM Users WHERE email = %s"
    
    try:
        cursor.execute(query, (email,))
        user = cursor.fetchone()

        if user and check_password_hash(user['password_hash'], password):
            # Login success, set session
            session['user_id'] = user['user_id']
            session['user_name'] = user['name']
            session['user_role'] = user['role']
            session.modified = True

            # --- THIS IS THE CORRECTED LOGIC ---
            # It now ONLY checks the 'role' column
            
            if user['role'] == 'admin' or user['role'] == 'manager':
                redirect_url = '/admin_dashboard'
            elif user['role'] == 'chef' or user['role'] == 'cashier' or user['role'] == 'delivery':
                # Also send delivery staff to the orders page
                redirect_url = '/admin/orders' 
            else:
                # All others (customers) go to dishes
                redirect_url = '/dishes'
            # --- END OF CORRECTION ---
            
            return jsonify({"redirect": redirect_url})
        else:
            # Invalid credentials
            return jsonify({"error": "Invalid email or password"}), 401
            
    except Error as e:
        print(f"Error during login: {e}")
        return jsonify({"error": "An internal error occurred"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
# --- API ROUTE FOR DISHES PAGE (Handles Filters) ---
@app.route('/api/dishes')
def get_dishes_filtered():
    args = request.args
    base_query = "SELECT dish_id, name, description, price, image_url, diet, spice_level, rating, is_bestselling FROM Dishes WHERE is_available = TRUE"
    where_clauses = []
    params = []

    # Diet Filter
    diets = args.getlist('diet')
    if diets:
        placeholders = ', '.join(['%s'] * len(diets))
        where_clauses.append(f"diet IN ({placeholders})")
        params.extend(diets)

    # Spice Level Filter
    spices = args.getlist('spice')
    if spices:
        placeholders = ', '.join(['%s'] * len(spices))
        where_clauses.append(f"spice_level IN ({placeholders})")
        params.extend(spices)

    # Popularity Filters
    popularities = args.getlist('popularity')
    if 'bestselling' in popularities:
        where_clauses.append("is_bestselling = TRUE")

    # Combine WHERE clauses
    if where_clauses:
        base_query += " AND " + " AND ".join(where_clauses)

    # Apply Sorting
    sort = args.get('sort')
    order_by_clause = ""
    if sort == 'price_asc':
        order_by_clause = " ORDER BY price ASC"
    elif sort == 'price_desc':
        order_by_clause = " ORDER BY price DESC"
    elif 'toprated' in popularities:
        order_by_clause = " ORDER BY rating DESC"

    final_query = base_query + order_by_clause

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)

    try:
        # print(f"Executing Query: {cursor.mogrify(final_query, params)}") # Debugging
        cursor.execute(final_query, params)
        dishes = cursor.fetchall()
        return jsonify(dishes)

    except Error as e:
        print(f"Error executing query: {e}")
        return jsonify({"error": "Failed to fetch dishes"}), 500
    finally:
        cursor.close()
        conn.close()

# --- NEW: Placeholder API Route for Adding to Cart ---
@app.route('/api/cart', methods=['GET'])
def get_cart():
    """Gets the current cart from the database for the logged-in user."""
    
    # --- Get user_id from session ---
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401 # Unauthorized

    cart_items_details = []
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True)
    try:
        # Query to join CartItems with Dishes to get all details
        query = """
            SELECT 
                ci.dish_id, 
                ci.quantity, 
                d.name, 
                d.price, 
                d.image_url 
            FROM CartItems ci
            JOIN Dishes d ON ci.dish_id = d.dish_id
            WHERE ci.user_id = %s
            ORDER BY ci.added_at ASC 
        """
        cursor.execute(query, (user_id,))
        cart_items_details = cursor.fetchall()
        
    except Error as e:
        print(f"Error fetching cart details from DB: {e}")
        return jsonify({"error": "Could not fetch cart details"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

    # Return structure expected by frontend JS
    return jsonify({'items': cart_items_details})


@app.route('/api/cart/add', methods=['POST'])
def add_to_cart_api():
    """Adds an item to the CartItems table after checking inventory."""
    
    # --- Get user_id from session ---
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    dish_id = data.get('dish_id')
    quantity_to_add = data.get('quantity', 1)

    # --- Validate input (keep existing validation) ---
    if not dish_id: return jsonify({"error": "Missing dish_id"}), 400
    try:
        dish_id = int(dish_id)
        quantity_to_add = int(quantity_to_add)
        if quantity_to_add <= 0: raise ValueError("Quantity must be positive")
    except (ValueError, TypeError):
         return jsonify({"error": "Invalid dish_id or quantity"}), 400

    # --- Step 1: Check Ingredient Availability (keep using placeholder) ---
    if not check_ingredient_availability(dish_id, quantity_to_add):
        return jsonify({"success": False, "error": "Insufficient ingredients available"}), 400

    # --- Step 2: Add/Update Item in Database ---
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    try:
        # Use INSERT ... ON DUPLICATE KEY UPDATE to handle existing items
        query = """
            INSERT INTO CartItems (user_id, dish_id, quantity, added_at) 
            VALUES (%s, %s, %s, NOW())
            ON DUPLICATE KEY UPDATE quantity = quantity + VALUES(quantity)
        """
        cursor.execute(query, (user_id, dish_id, quantity_to_add))
        conn.commit()
        print(f"Cart DB updated for user {user_id}, dish {dish_id}") # Debugging
        return jsonify({"success": True, "message": "Item added to cart"})
        
    except Error as e:
        conn.rollback()
        print(f"Error adding to cart DB: {e}")
        return jsonify({"error": "Failed to add item to cart database"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/cart/update', methods=['POST'])
def update_cart_item():
    """Updates the quantity of an item in the CartItems table."""
    
    # --- Get user_id from session ---
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    dish_id = data.get('item_id') # Match JS payload
    new_quantity = data.get('quantity')

    # --- Validate input (keep existing validation) ---
    if not dish_id or new_quantity is None: return jsonify({"error": "Missing item_id or quantity"}), 400
    try:
        dish_id = int(dish_id)
        new_quantity = int(new_quantity)
        # If quantity is 0 or less, we should REMOVE the item instead
        if new_quantity <= 0: 
            return remove_cart_item() # Call the remove function
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid item_id or quantity"}), 400

    # --- TODO: Optional: Check if the *increase* in quantity is available ---
    # This requires fetching current quantity first, then calling check_ingredient_availability

    # --- Update Database ---
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    try:
        query = """
            UPDATE CartItems 
            SET quantity = %s 
            WHERE user_id = %s AND dish_id = %s
        """
        cursor.execute(query, (new_quantity, user_id, dish_id))
        conn.commit()
        
        if cursor.rowcount == 0: # Check if any row was actually updated
             return jsonify({"error": "Item not found in cart or quantity unchanged"}), 404
             
        print(f"Cart DB quantity updated for user {user_id}, dish {dish_id}") # Debugging
        # Return the updated cart data by calling get_cart
        return get_cart() 
        
    except Error as e:
        conn.rollback()
        print(f"Error updating cart DB quantity: {e}")
        return jsonify({"error": "Failed to update item quantity"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/cart/remove', methods=['POST']) # Or DELETE
def remove_cart_item():
    """Removes an item from the CartItems table."""
    
    # --- Get user_id from session ---
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    dish_id = data.get('item_id') # Match JS payload

    # --- Validate input (keep existing validation) ---
    if not dish_id: return jsonify({"error": "Missing item_id"}), 400
    try:
        dish_id = int(dish_id)
    except (ValueError, TypeError):
        return jsonify({"error": "Invalid item_id"}), 400

    # --- Delete from Database ---
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    try:
        query = "DELETE FROM CartItems WHERE user_id = %s AND dish_id = %s"
        cursor.execute(query, (user_id, dish_id))
        conn.commit()
        
        if cursor.rowcount == 0:
            # Item might have already been removed by another request, still return success
            print(f"Item {dish_id} not found in cart for user {user_id}, but requested removal.")
        else:
             print(f"Cart DB item removed for user {user_id}, dish {dish_id}") # Debugging
             
        # Return the updated cart data
        return get_cart()
        
    except Error as e:
        conn.rollback()
        print(f"Error removing item from cart DB: {e}")
        return jsonify({"error": "Failed to remove item from cart"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/checkout')
def serve_checkout_page():
    """Serves the checkout page."""
    user_id = session.get('user_id')
    if not user_id:
        # If not logged in, redirect to login
        # Make sure redirect and url_for are imported at the top
        from flask import redirect, url_for 
        return redirect(url_for('serve_login')) # Correctly returns if NOT logged in

    # --- THIS LINE MUST EXIST AND BE AT THIS INDENTATION LEVEL ---
    return render_template('checkout.html')
# --- NEW: ADDRESS API ROUTES ---

@app.route('/api/addresses', methods=['GET'])
def get_addresses():
    """Fetches saved addresses for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    addresses = []
    try:
        
        query = """
            SELECT address_id, address_line1, address_line2, city, pincode, 
                   state, landmark, is_default, address_type -- Make sure address_type is selected
            FROM Addresses 
            WHERE user_id = %s 
            ORDER BY is_default DESC, created_at DESC
        """
        cursor.execute(query, (user_id,))
        addresses = cursor.fetchall()
    except Error as e:
        print(f"Error fetching addresses: {e}")
        return jsonify({"error": "Could not fetch addresses"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

    return jsonify({"addresses": addresses})

@app.route('/api/addresses/add', methods=['POST'])
def add_address():
    """Adds a new address for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    required_fields = ['address_line1', 'city', 'pincode', 'state']
    if not all(data.get(field) for field in required_fields):
        return jsonify({"success": False, "message": "Missing required address fields."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "message": "Database connection failed."}), 500

    cursor = conn.cursor()
    new_address_id = None
    try:
        query = """
            INSERT INTO Addresses (user_id, address_line1, address_line2, city, 
                                   pincode, state, landmark, is_default, address_type) -- Added address_type
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) -- Added placeholder
        """
        params = (
            user_id, data['address_line1'], data.get('address_line2'), data['city'],
            data['pincode'], data['state'], data.get('landmark'),
            data.get('is_default', False),
            data.get('address_type', 'Home') # Get address_type, default to 'Home'
        )
        cursor.execute(query, params)
        new_address_id = cursor.lastrowid
        conn.commit()
        return jsonify({"success": True, "message": "Address added successfully.", "address_id": new_address_id})

    except Error as e:
        conn.rollback()
        print(f"Error adding address: {e}")
        return jsonify({"success": False, "message": "Failed to save address."}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

# --- Keep your other routes like /api/place_order, /api/login etc. below ---
@app.route('/api/place_order', methods=['POST'])
def place_order():
    """
    Handles placing the order:
    1. Checks login status.
    2. Validates address.
    3. Fetches cart items.
    4. **Crucially: Checks ingredient stock WITH LOCKING within a transaction (Placeholder).**
    5. Creates Order and OrderItems records.
    6. Deducts ingredients (Placeholder).
    7. Clears the cart.
    """
    # --- 1. Check Login ---
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"success": False, "error": "User not logged in"}), 401

    # --- 2. Validate Address ---
    data = request.json
    address_id = data.get('address_id')
    if not address_id:
        return jsonify({"success": False, "error": "Delivery address not selected"}), 400
    try:
        address_id = int(address_id) # Ensure it's an integer
    except (ValueError, TypeError):
        return jsonify({"success": False, "error": "Invalid address ID"}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    new_order_id = None

    try:
        # --- Start Transaction ---
        conn.start_transaction()

        # --- 3. Get Cart Items and Lock Dishes for Price Check ---
        cart_query = """
            SELECT ci.dish_id, ci.quantity, d.price, d.name
            FROM CartItems ci
            JOIN Dishes d ON ci.dish_id = d.dish_id
            WHERE ci.user_id = %s
            FOR UPDATE OF d -- Lock dish rows to ensure price doesn't change during checkout
        """
        cursor.execute(cart_query, (user_id,))
        cart_items = cursor.fetchall()

        if not cart_items:
            conn.rollback() # Release locks if any
            return jsonify({"success": False, "error": "Your cart is empty"}), 400

        # --- 4. Check Ingredient Availability WITH LOCKING (Placeholder) ---
        # Requires Dish_Ingredients table and real logic in check_ingredient_availability
        insufficient_items = []
        total_amount = 0.0

        for item in cart_items:
             current_price = float(item['price']) # Ensure price is float
             total_amount += current_price * item['quantity']
             # Replace this placeholder check with a real database check inside the transaction
             if not check_ingredient_availability(item['dish_id'], item['quantity']):
                  insufficient_items.append(item['name'])

        if insufficient_items:
             conn.rollback() # Release locks
             error_message = f"Insufficient stock for: {', '.join(insufficient_items)}. Please adjust your cart."
             # Use 409 Conflict status code for stock issues
             return jsonify({"success": False, "error": error_message}), 409

        # --- 5. Create Order Record ---
        subtotal = total_amount
        taxes = subtotal * 0.05 # Example 5% tax
        delivery_fee = 40.00 # Fixed fee for now
        final_total = subtotal + taxes + delivery_fee

        order_query = """
            INSERT INTO Orders (user_id, address_id, total_amount, payment_status, status)
            VALUES (%s, %s, %s, 'Paid', 'Confirmed')
        """
        # Assume 'Paid' due to mock payment, 'Confirmed' as initial status
        cursor.execute(order_query, (user_id, address_id, final_total))
        new_order_id = cursor.lastrowid

        # --- Create OrderItems Records ---
        order_items_query = """
            INSERT INTO OrderItems (order_id, dish_id, quantity, price_at_purchase)
            VALUES (%s, %s, %s, %s)
        """
        order_items_data = [
            (new_order_id, item['dish_id'], item['quantity'], item['price'])
            for item in cart_items
        ]
        cursor.executemany(order_items_query, order_items_data)

        # --- 6. Deduct Ingredients (Placeholder) ---
        # TODO: Implement real ingredient deduction using Dish_Ingredients table
        # UPDATE Ingredients SET quantity_in_stock = quantity_in_stock - (required * quantity) WHERE ingredient_id = ...
        for item in cart_items:
            dish_id_ordered = item['dish_id']
            quantity_ordered = item['quantity']

            # Find all ingredients required for this specific dish_id
            ingredients_needed_query = """
                SELECT ingredient_id, quantity_required
                FROM Dish_Ingredients
                WHERE dish_id = %s
            """
            cursor.execute(ingredients_needed_query, (dish_id_ordered,))
            required_ingredients = cursor.fetchall()

            # For each required ingredient, deduct the total amount used
            for req_ing in required_ingredients:
                ingredient_id_to_update = req_ing['ingredient_id']
                # Calculate total needed: (required per dish) * (number of dishes ordered)
                total_quantity_to_deduct = float(req_ing['quantity_required']) * quantity_ordered

                # Prepare and execute the UPDATE statement
                deduct_stock_query = """
                    UPDATE Ingredients
                    SET quantity_in_stock = quantity_in_stock - %s
                    WHERE ingredient_id = %s
                """
                cursor.execute(deduct_stock_query, (total_quantity_to_deduct, ingredient_id_to_update))
                print(f"Deducted {total_quantity_to_deduct} from ingredient {ingredient_id_to_update} for order {new_order_id}") # Optional: for logging

        # --- (Keep the existing Step 7: Clear User's Cart) ---
        clear_cart_query = "DELETE FROM CartItems WHERE user_id = %s"
        cursor.execute(clear_cart_query, (user_id,))

        # --- (Keep the existing Commit Transaction) ---
        conn.commit()

        # --- 7. Clear User's Cart ---
        clear_cart_query = "DELETE FROM CartItems WHERE user_id = %s"
        cursor.execute(clear_cart_query, (user_id,))

        # --- Commit Transaction ---
        conn.commit()

        print(f"Order {new_order_id} placed successfully for user {user_id}")
        # Return success and the new order ID
        return jsonify({"success": True, "order_id": new_order_id})

    except Error as e:
        # --- Rollback Transaction on Error ---
        conn.rollback()
        print(f"Error placing order: {e}")
        return jsonify({"success": False, "error": "An error occurred while placing your order."}), 500

    finally:
        # Ensure connection is closed
        if conn and conn.is_connected():
            cursor.close()
            conn.close()
       
@app.route('/api/addresses/update', methods=['PUT']) # Using PUT for update
def update_address():
    """Updates an existing address for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    address_id = data.get('address_id') # ID of the address to update
    
    # Basic validation
    required_fields = ['address_line1', 'city', 'pincode', 'state', 'address_type']
    if not address_id or not all(data.get(field) for field in required_fields):
        return jsonify({"success": False, "message": "Missing address ID or required fields."}), 400
    try:
        address_id = int(address_id)
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid Address ID."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "message": "Database connection failed."}), 500

    cursor = conn.cursor()
    try:
        query = """
            UPDATE Addresses 
            SET address_line1 = %s, address_line2 = %s, city = %s, 
                pincode = %s, state = %s, landmark = %s, address_type = %s
            WHERE address_id = %s AND user_id = %s 
        """
        # Ensure user can only update their own addresses
        params = (
            data['address_line1'], data.get('address_line2'), data['city'],
            data['pincode'], data['state'], data.get('landmark'),
            data['address_type'], address_id, user_id
        )
        cursor.execute(query, params)
        conn.commit()

        if cursor.rowcount == 0:
             # No rows updated - either address_id didn't exist or didn't belong to user
             return jsonify({"success": False, "message": "Address not found or update failed."}), 404
        
        return jsonify({"success": True, "message": "Address updated successfully."})
        
    except Error as e:
        conn.rollback()
        print(f"Error updating address: {e}")
        return jsonify({"success": False, "message": "Failed to update address."}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
# --- Route to serve profile.html ---
@app.route('/profile')
def serve_profile_page():
    """Serves the user profile page."""
    user_id = session.get('user_id')
    if not user_id:
        # Redirect to login if user isn't logged in
        return redirect(url_for('serve_login')) 
    # If logged in, show the profile page
    return render_template('profile.html')
@app.route('/logout')
def logout():
    """Clears the session and redirects to the login page."""
    session.clear() # Remove all data from the session
    # Redirect to login page after logout
    return redirect(url_for('serve_login'))
# --- ADD THESE 3 FUNCTIONS TO YOUR app.py ---

@app.route('/api/addresses/delete', methods=['POST']) # Using POST for simplicity, could be DELETE
def delete_address():
    """Deletes an address for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    address_id = data.get('address_id')

    if not address_id:
        return jsonify({"success": False, "message": "Missing address ID."}), 400
    try:
        address_id = int(address_id)
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid Address ID."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "message": "Database connection failed."}), 500

    cursor = conn.cursor()
    try:
        # Ensure user can only delete their own address
        query = "DELETE FROM Addresses WHERE address_id = %s AND user_id = %s"
        cursor.execute(query, (address_id, user_id))
        conn.commit()

        if cursor.rowcount == 0:
            # Address not found or didn't belong to user
            return jsonify({"success": False, "message": "Address not found or deletion failed."}), 404
        else:
            return jsonify({"success": True, "message": "Address deleted successfully."})

    except Error as e:
        conn.rollback()
        print(f"Error deleting address: {e}")
        # Check for foreign key constraint errors (if address is used in an order)
        if e.errno == 1451: # Cannot delete or update a parent row: a foreign key constraint fails
             return jsonify({"success": False, "message": "Cannot delete address as it is linked to past orders."}), 400
        return jsonify({"success": False, "message": "Failed to delete address."}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

@app.route('/api/addresses/set_default', methods=['POST'])
def set_default_address():
    """Sets a specific address as default for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    data = request.json
    address_id = data.get('address_id')

    if not address_id:
        return jsonify({"success": False, "message": "Missing address ID."}), 400
    try:
        address_id = int(address_id)
    except (ValueError, TypeError):
        return jsonify({"success": False, "message": "Invalid Address ID."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "message": "Database connection failed."}), 500

    cursor = conn.cursor()
    try:
        # Transaction: Unset old default, then set new default
        conn.start_transaction()
        # 1. Unset any existing default for this user
        cursor.execute("UPDATE Addresses SET is_default = FALSE WHERE user_id = %s", (user_id,))
        # 2. Set the new default address
        cursor.execute("UPDATE Addresses SET is_default = TRUE WHERE address_id = %s AND user_id = %s", (address_id, user_id))
        conn.commit()

        if cursor.rowcount == 0:
             # If the second update failed (address not found or wrong user), rollback occurred implicitly? Check.
             # Need explicit rollback if first succeeded but second failed. Let's adjust.
             conn.rollback() # Rollback if second update didn't affect rows
             return jsonify({"success": False, "message": "Address not found or update failed."}), 404

        return jsonify({"success": True, "message": "Default address updated."})

    except Error as e:
        conn.rollback() # Explicit rollback on error
        print(f"Error setting default address: {e}")
        return jsonify({"success": False, "message": "Failed to set default address."}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/orders', methods=['GET'])
def get_order_history():
    """Fetches past order history for the logged-in user."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    orders_list = []
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    try:
        # Fetch basic order details, join with address for context
        query = """
            SELECT 
                o.order_id, o.order_date, o.total_amount, o.status,
                a.address_line1, a.city 
            FROM Orders o
            JOIN Addresses a ON o.address_id = a.address_id
            WHERE o.user_id = %s
            ORDER BY o.order_date DESC
            LIMIT 50 -- Limit results for performance
        """
        cursor.execute(query, (user_id,))
        orders_list = cursor.fetchall()
        
        # --- Optional Enhancement: Fetch items for each order ---
        # If orders_list is not empty:
        #   order_ids = [o['order_id'] for o in orders_list]
        #   placeholders = ...
        #   items_query = f"SELECT oi.order_id, oi.quantity, d.name FROM OrderItems oi JOIN Dishes d ON oi.dish_id = d.dish_id WHERE oi.order_id IN ({placeholders})"
        #   cursor.execute(items_query, order_ids)
        #   items_by_order = {}
        #   for item in cursor.fetchall():
        #       if item['order_id'] not in items_by_order: items_by_order[item['order_id']] = []
        #       items_by_order[item['order_id']].append(item)
        #   # Add items to the orders_list dictionaries
        #   for order in orders_list:
        #       order['items'] = items_by_order.get(order['order_id'], [])
        # --- End Enhancement ---

    except Error as e:
        print(f"Error fetching order history: {e}")
        return jsonify({"error": "Could not fetch order history"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

    return jsonify({"orders": orders_list})
# --- ADD THESE 3 FUNCTIONS TO app.py ---

@app.route('/order/<int:order_id>')
def serve_order_tracking_page(order_id):
    """Serves the order tracking page for a specific order."""
    user_id = session.get('user_id')
    if not user_id:
        return redirect(url_for('serve_login')) # Redirect if not logged in

    # Check if the order belongs to the user
    conn = get_db_connection()
    if conn is None:
        return "Database connection error", 500
    cursor = conn.cursor(dictionary=True)
    try:
        cursor.execute("SELECT user_id FROM Orders WHERE order_id = %s", (order_id,))
        order = cursor.fetchone()
        if not order or order['user_id'] != user_id:
             # If order doesn't exist or doesn't belong to user, redirect to profile
             print(f"User {user_id} tried to access order {order_id} not belonging to them.")
             return redirect(url_for('serve_profile_page'))
    except Error as e:
         print(f"Error checking order ownership: {e}")
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

    # User is logged in and owns the order, render the page
    return render_template('order.html', order_id=order_id)


@app.route('/api/order/details/<int:order_id>')
def get_order_details(order_id):
    """Fetches full details for a specific order."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    order_details = None
    order_items = []

    try:
        # Fetch basic order details and joined address
        order_query = """
            SELECT 
                o.order_id, o.order_date, o.total_amount, o.status,
                a.address_line1, a.address_line2, a.city, a.pincode, a.state, a.landmark 
            FROM Orders o
            JOIN Addresses a ON o.address_id = a.address_id
            WHERE o.order_id = %s AND o.user_id = %s 
        """ # Ensure user can only fetch their own order
        cursor.execute(order_query, (order_id, user_id))
        order_details = cursor.fetchone()

        if not order_details:
            return jsonify({"error": "Order not found or access denied"}), 404

        # Fetch associated items
        items_query = """
            SELECT oi.quantity, oi.price_at_purchase, d.name, d.dish_id 
            FROM OrderItems oi
            JOIN Dishes d ON oi.dish_id = d.dish_id
            WHERE oi.order_id = %s
        """
        cursor.execute(items_query, (order_id,))
        order_items = cursor.fetchall()

        # Combine results
        full_details = {
            "order_id": order_details['order_id'],
            "order_date": order_details['order_date'],
            "total_amount": order_details['total_amount'],
            "status": order_details['status'],
            "address": {
                 "address_line1": order_details.get('address_line1'),
                 "address_line2": order_details.get('address_line2'),
                 "city": order_details.get('city'),
                 "pincode": order_details.get('pincode'),
                 "state": order_details.get('state'),
                 "landmark": order_details.get('landmark'),
            },
            "items": order_items
        }
        return jsonify(full_details)

    except Error as e:
        print(f"Error fetching order details: {e}")
        return jsonify({"error": "Could not fetch order details"}), 500
    finally:
        if conn and conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/order/status/<int:order_id>')
def get_order_status(order_id):
    """Fetches the current status for a specific order."""
    user_id = session.get('user_id')
    if not user_id:
        return jsonify({"error": "User not logged in"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    try:
        query = "SELECT status FROM Orders WHERE order_id = %s AND user_id = %s"
        cursor.execute(query, (order_id, user_id))
        result = cursor.fetchone()
        if result:
            return jsonify({"status": result['status']})
        else:
            return jsonify({"error": "Order not found or access denied"}), 404
    except Error as e:
        print(f"Error fetching order status: {e}")
        return jsonify({"error": "Could not fetch order status"}), 500
    finally:
        if conn and conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/admin_dashboard')
def serve_admin_dashboard():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # --- THIS IS THE CORRECTED LOGIC ---
    # Only allow 'admin' or 'manager' to see this specific page
    if not user_id or user_role not in ('admin', 'manager'):
        # If a chef or cashier tries to access this, send them to their page
        if user_role in ('chef', 'cashier'):
            return redirect(url_for('serve_admin_orders'))
        # Otherwise, send back to login
        return redirect(url_for('serve_login'))
        
    return render_template('admin_dashboard.html')

# (Placeholder routes for admin navigation)
@app.route('/admin/orders')
def serve_admin_orders():
    """Serves the main Order Management (Kanban) page for all staff."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # Allow all staff roles to see this page
    allowed_roles = ['admin', 'manager', 'chef', 'cashier', 'delivery']
    if not user_id or user_role not in allowed_roles:
        return redirect(url_for('serve_login'))
        
    # Pass the user's role to the template
    # This lets the frontend hide/show buttons
    return render_template('admin_orders.html', user_role=user_role)


@app.route('/admin/menu')
def serve_admin_menu():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # Security: Only admin or manager can edit the menu
    if not user_id or user_role not in ('admin', 'manager'):
        if user_role in ('chef', 'cashier', 'delivery'):
             return redirect(url_for('serve_admin_orders'))
        return redirect(url_for('serve_login'))
        
    # Serve the new HTML page
    return render_template('admin_menu.html')
@app.route('/admin/inventory')
def serve_admin_inventory():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # Security: Only admin or manager can see inventory
    if not user_id or user_role not in ('admin', 'manager'):
        if user_role in ('chef', 'cashier', 'delivery'):
             return redirect(url_for('serve_admin_orders'))
        return redirect(url_for('serve_login'))
        
    # Serve the new HTML page
    return render_template('admin_inventory.html')

@app.route('/admin/staff')
def serve_admin_staff():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # --- This security check is CRITICAL ---
    # Only allow 'admin' to manage staff
    if not user_id or user_role != 'admin':
        # Send anyone else back to their dashboard or login
        if user_role in ('manager', 'chef', 'cashier', 'delivery'):
             return redirect(url_for('serve_admin_orders'))
        return redirect(url_for('serve_login'))
        
    # Serve the new HTML page you're about to create
    return render_template('admin_staff.html')

@app.route('/admin/waste')
def serve_admin_waste():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # Security: Only admin or manager can see waste reports
    if not user_id or user_role not in ('admin', 'manager'):
        if user_role in ('chef', 'cashier', 'delivery'):
             return redirect(url_for('serve_admin_orders'))
        return redirect(url_for('serve_login'))
        
    # Serve the new HTML page
    return render_template('admin_waste.html')
    
@app.route('/admin/analytics')
def serve_admin_analytics():
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    
    # Security: Only 'admin' can see analytics
    if not user_id or user_role != 'admin':
        if user_role in ('manager', 'chef', 'cashier', 'delivery'):
             return redirect(url_for('serve_admin_orders'))
        return redirect(url_for('serve_login'))
        
    # Serve the new HTML page
    return render_template('admin_analytics.html')
# ===================================
# === ADMIN API ROUTES ===
# ===================================

@app.route('/api/admin/dashboard-summary')
def get_dashboard_summary():
    """Fetches stats and alerts for the admin dashboard."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role != 'admin': 
        return jsonify({"error": "Unauthorized"}), 401
    
    conn = get_db_connection()
    if conn is None: 
        return jsonify({"error": "Database connection failed"}), 500
    
    cursor = conn.cursor(dictionary=True)
    stats = { "revenue": 0, "orders": 0, "newCustomers": 0, "lowStockCount": 0 }
    alerts = []
    
    try:
        # --- 1. Get Stats ---
        # Today's Revenue & Orders
        cursor.execute("""
            SELECT 
                SUM(total_amount) as total_revenue, 
                COUNT(order_id) as total_orders
            FROM Orders 
            WHERE DATE(order_date) = CURDATE()
        """)
        order_stats = cursor.fetchone()
        if order_stats:
            stats['revenue'] = order_stats['total_revenue'] or 0
            stats['orders'] = order_stats['total_orders'] or 0
            
        # New Customers Today
        cursor.execute("""
            SELECT COUNT(user_id) as new_customers
            FROM Users
            WHERE DATE(created_at) = CURDATE() AND role = 'customer'
        """)
        customer_stats = cursor.fetchone()
        if customer_stats: 
            stats['newCustomers'] = customer_stats['new_customers'] or 0
        
        # Count low stock items
        cursor.execute("SELECT COUNT(ingredient_id) as low_stock_count FROM Ingredients WHERE quantity_in_stock <= reorder_level")
        low_stock_data = cursor.fetchone()
        if low_stock_data: 
            stats['lowStockCount'] = low_stock_data['low_stock_count'] or 0

        # --- 2. Get Alerts ---
        # Low Stock Alerts
        cursor.execute("""
            SELECT name, quantity_in_stock, unit, reorder_level 
            FROM Ingredients 
            WHERE quantity_in_stock <= reorder_level
        """)
        low_stock_items = cursor.fetchall()
        for item in low_stock_items:
            alerts.append({
                "type": "stock",
                "title": f"Low Stock: {item['name']}",
                "message": f"Only {item['quantity_in_stock']}{item['unit']} left. Reorder level is {item['reorder_level']}{item['unit']}."
            })
        
        # Waste Alerts (Expiring Soon)
        cursor.execute("""
            SELECT name, quantity_in_stock, unit, expiry_date
            FROM Ingredients 
            WHERE expiry_date BETWEEN CURDATE() AND DATE_ADD(CURDATE(), INTERVAL 3 DAY)
        """)
        expiring_items = cursor.fetchall()
        for item in expiring_items:
            alerts.append({
                "type": "waste",
                "title": f"Expiring Soon: {item['name']}",
                "message": f"{item['quantity_in_stock']}{item['unit']} will expire on {item['expiry_date']}."
            })

    except Error as e:
        print(f"Error loading dashboard summary: {e}")
        # Don't crash, just return error info
        alerts = [{"type": "error", "title": "Error Loading Data", "message": "Could not fetch summary data."}]
    finally:
        if conn.is_connected(): 
            cursor.close()
            conn.close()
            
    return jsonify({"stats": stats, "alerts": alerts})


@app.route('/api/admin/live-orders')
def get_live_orders():
    """Fetches recent orders for the live feed."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role != 'admin': 
        return jsonify({"error": "Unauthorized"}), 401
    
    conn = get_db_connection()
    if conn is None: 
        return jsonify({"error": "Database connection failed"}), 500
    
    cursor = conn.cursor(dictionary=True)
    orders = []
    try:
        # Get new orders (Confirmed) or in-progress (Preparing)
        query = """
            SELECT o.order_id, o.total_amount, o.order_date, COUNT(oi.order_item_id) as item_count
            FROM Orders o
            JOIN OrderItems oi ON o.order_id = oi.order_id
            WHERE o.status IN ('Confirmed', 'Preparing')
            GROUP BY o.order_id
            ORDER BY o.order_date DESC
            LIMIT 10
        """
        cursor.execute(query)
        recent_orders = cursor.fetchall()
        
        for order in recent_orders:
            # Format time_ago
            time_diff = datetime.now() - order['order_date']
            time_ago = "Just now"
            minutes_ago = int(time_diff.total_seconds() // 60)
            if minutes_ago > 0:
                time_ago = f"{minutes_ago} min ago"

            orders.append({
                "id": order['order_id'],
                "itemCount": order['item_count'],
                "total": order['total_amount'],
                "time_ago": time_ago
            })
            
    except Error as e:
        print(f"Error loading live orders: {e}")
    finally:
        if conn.is_connected(): 
            cursor.close()
            conn.close()

    return jsonify({"orders": orders})
@app.route('/api/admin/get-all-orders')
def get_all_orders():
    """
    Fetches all active orders (Confirmed, Preparing, Ready, OutForDelivery)
    and their associated items for the Kanban board.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')

    # Security: Ensure only authorized staff can access this
    allowed_roles = ['admin', 'manager', 'chef', 'cashier', 'delivery']
    if not user_id or user_role not in allowed_roles:
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    orders_dict = {} # Use a dict for easy lookup

    try:
        # 1. Fetch all active orders
        order_query = """
            SELECT order_id, order_date, total_amount, status
            FROM Orders
            WHERE status IN ('Confirmed', 'Preparing', 'Ready', 'OutForDelivery')
            ORDER BY order_date ASC
        """
        cursor.execute(order_query)
        active_orders = cursor.fetchall()

        if not active_orders:
            # No orders, return empty list
            cursor.close()
            conn.close()
            return jsonify({"orders": []})

        # 2. Build a dictionary and get list of order IDs for the next query
        order_ids = []
        for order in active_orders:
            order_id = order['order_id']
            order_ids.append(order_id)
            orders_dict[order_id] = {
                "order_id": order_id,
                # Format date as ISO string for JavaScript
                "order_date": order['order_date'].isoformat(), 
                "total_amount": order['total_amount'],
                "status": order['status'],
                "items": [] # Initialize empty items list
            }
        
        # 3. Fetch all items for these orders
        # Using a format-string for IN-clause is safe here because order_ids
        # are integers fetched directly from our DB in the previous step.
        placeholders = ','.join(['%s'] * len(order_ids))
        items_query = f"""
            SELECT oi.order_id, oi.quantity, d.name
            FROM OrderItems oi
            JOIN Dishes d ON oi.dish_id = d.dish_id
            WHERE oi.order_id IN ({placeholders})
        """
        cursor.execute(items_query, tuple(order_ids))
        order_items = cursor.fetchall()

        # 4. Map items back to their orders
        for item in order_items:
            order_id = item['order_id']
            if order_id in orders_dict:
                orders_dict[order_id]['items'].append({
                    "quantity": item['quantity'],
                    "name": item['name']
                })
        
        # 5. Return the list of order objects
        return jsonify({"orders": list(orders_dict.values())})

    except Error as e:
        print(f"Error fetching all orders: {e}")
        return jsonify({"error": "Could not fetch orders"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


# --- API ROUTE TO UPDATE ORDER STATUS FROM KANBAN ---
@app.route('/api/admin/update-order-status', methods=['POST'])
def update_order_status():
    """
    Updates an order's status.
    This performs backend role validation to ensure a user
    is allowed to make the requested status change.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')

    # Security: Check basic login
    allowed_roles = ['admin', 'manager', 'chef', 'cashier', 'delivery']
    if not user_id or user_role not in allowed_roles:
        return jsonify({"error": "Unauthorized"}), 401

    data = request.json
    order_id = data.get('order_id')
    new_status = data.get('new_status')

    if not order_id or not new_status:
        return jsonify({"success": False, "error": "Missing order_id or new_status"}), 400

    # --- Backend Role Validation ---
    # Define who can perform which action. This is CRITICAL.
    # This mirrors your frontend JS logic but enforces it on the server.
    
    conn = get_db_connection()
    if conn is None: 
        return jsonify({"success": False, "error": "Database connection failed"}), 500
    
    cursor = conn.cursor(dictionary=True)
    
    try:
        # Get current status from DB to prevent errors and check permissions
        cursor.execute("SELECT status FROM Orders WHERE order_id = %s", (order_id,))
        order = cursor.fetchone()

        if not order:
            return jsonify({"success": False, "error": "Order not found"}), 404

        current_status = order['status']

        # Check permissions for the *specific transition*
        can_update = False
        
        # 1. 'Confirmed' -> 'Preparing' (Chef, Manager, Admin)
        if current_status == 'Confirmed' and new_status == 'Preparing':
            if user_role in ['chef', 'manager', 'admin']:
                can_update = True
        
        # 2. 'Preparing' -> 'Ready' (Chef, Manager, Admin)
        elif current_status == 'Preparing' and new_status == 'Ready':
            if user_role in ['chef', 'manager', 'admin']:
                can_update = True

        # 3. 'Ready' -> 'OutForDelivery' (Cashier, Delivery, Manager, Admin)
        elif current_status == 'Ready' and new_status == 'OutForDelivery':
            if user_role in ['cashier', 'delivery', 'manager', 'admin']:
                can_update = True
                
        # 4. 'OutForDelivery' -> 'Delivered' (Delivery, Manager, Admin)
        elif current_status == 'OutForDelivery' and new_status == 'Delivered':
            if user_role in ['delivery', 'manager', 'admin']:
                can_update = True
        
        # --- Add other transitions if needed (e.g., Cancelled) ---

        if not can_update:
            # Deny the request if the role doesn't match the action
            return jsonify({
                "success": False, 
                "error": f"Access denied: Role '{user_role}' cannot move order from '{current_status}' to '{new_status}'."
            }), 403 # 403 Forbidden

        # --- Perform Update ---
        update_query = "UPDATE Orders SET status = %s WHERE order_id = %s"
        cursor.execute(update_query, (new_status, order_id))
        conn.commit()

        if cursor.rowcount == 0:
            return jsonify({"success": False, "error": "Order not found or status unchanged"}), 404
            
        return jsonify({"success": True, "message": f"Order {order_id} updated to {new_status}"})

    except Error as e:
        conn.rollback()
        print(f"Error updating order status: {e}")
        return jsonify({"success": False, "error": "Database error during status update"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()

@app.route('/api/admin/staff-list', methods=['GET'])
def get_staff_list():
    """Fetches all non-customer users for the staff management page."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')

    # Security: Only admin can view the staff list
    if not user_id or user_role != 'admin':
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    try:
        # Select all users who are NOT 'customer'
        query = """
            SELECT user_id, name, email, role, created_at 
            FROM Users 
            WHERE role != 'customer'
            ORDER BY name ASC
        """
        cursor.execute(query)
        staff_list = cursor.fetchall()
        return jsonify(staff_list)
        
    except Error as e:
        print(f"Error fetching staff list: {e}")
        return jsonify({"error": "Could not fetch staff list"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/create-staff', methods=['POST'])
def create_staff_member():
    """Creates a new staff member. (Admin Only)"""
    user_id = session.get('user_id')
    user_role = session.get('user_role')

    # Security: Only admin can create new staff
    if not user_id or user_role != 'admin':
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    name = data.get('name')
    email = data.get('email')
    password = data.get('password')
    role = data.get('role')

    # --- Validation ---
    if not all([name, email, password, role]):
        return jsonify({"success": False, "error": "All fields are required"}), 400
        
    valid_roles = ['admin', 'manager', 'chef', 'cashier', 'delivery']
    if role not in valid_roles:
        return jsonify({"success": False, "error": "Invalid role specified"}), 400

    # --- Hash the password ---
    hashed_password = generate_password_hash(password)

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500

    cursor = conn.cursor()
    query = "INSERT INTO Users (name, email, password_hash, role) VALUES (%s, %s, %s, %s)"

    try:
        cursor.execute(query, (name, email, hashed_password, role))
        conn.commit()
        return jsonify({"success": True, "message": "Staff member created successfully"}), 201

    except mysql.connector.Error as err:
        conn.rollback()
        if err.errno == 1062: # Duplicate entry for email
            return jsonify({"success": False, "error": "An account with this email already exists"}), 409
        else:
            print(f"Error creating staff: {err}")
            return jsonify({"success": False, "error": "Database error"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/admin/inventory', methods=['GET'])
def get_inventory():
    """
    Fetches all ingredients, with optional filters for
    'low_stock' or 'expiring_soon'.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"error": "Unauthorized"}), 401

    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    
    # --- Start a single, robust try block ---
    try:
        filter_type = request.args.get('filter', 'all')
        base_query = "SELECT * FROM Ingredients"
        params = []
        
        if filter_type == 'low_stock':
            base_query += " WHERE quantity_in_stock <= reorder_level"
        
        elif filter_type == 'expiring_soon':
            # This line requires 'import datetime' at the top of your file
            one_day_later = datetime.date.today() + datetime.timedelta(days=1)
            base_query += " WHERE expiry_date BETWEEN CURDATE() AND %s"
            params.append(one_day_later)
            
        base_query += " ORDER BY name ASC"
        
        cursor.execute(base_query, params)
        ingredients = cursor.fetchall()
        
        # --- Safely convert dates to strings ---
        for item in ingredients:
            if item.get('expiry_date'): # .get() safely handles NULL
                item['expiry_date'] = item['expiry_date'].isoformat()
            if item.get('last_updated'): # .get() safely handles NULL
                item['last_updated'] = item['last_updated'].isoformat()
        
        return jsonify(ingredients)
        
    except Exception as e: # --- This now catches ALL exceptions ---
        # This will catch NameError, AttributeError, and mysql.connector.Error
        print(f"CRITICAL ERROR fetching inventory: {e}")
        return jsonify({"error": "Could not fetch inventory"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/inventory/add', methods=['POST'])
def add_ingredient():
    """Adds a new ingredient to the inventory."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    
    # Required fields from your schema
    name = data.get('name')
    unit = data.get('unit')
    quantity = data.get('quantity_in_stock', 0)
    reorder_level = data.get('reorder_level', 5) # Default from your schema
    cost = data.get('cost_per_unit', 0)
    
    # Optional field
    expiry_date = data.get('expiry_date') or None # Handle empty string
    
    if not name or not unit:
        return jsonify({"success": False, "error": "Name and Unit are required"}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500

    cursor = conn.cursor()
    query = """
        INSERT INTO Ingredients 
        (name, quantity_in_stock, unit, reorder_level, cost_per_unit, expiry_date) 
        VALUES (%s, %s, %s, %s, %s, %s)
    """
    try:
        cursor.execute(query, (name, quantity, unit, reorder_level, cost, expiry_date))
        conn.commit()
        return jsonify({"success": True, "message": "Ingredient added successfully"}), 201
        
    except mysql.connector.Error as err:
        conn.rollback()
        if err.errno == 1062: # Duplicate entry for 'name'
            return jsonify({"success": False, "error": "An ingredient with this name already exists"}), 409
        else:
            print(f"Error adding ingredient: {err}")
            return jsonify({"success": False, "error": "Database error"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/inventory/update-stock', methods=['POST'])
def update_ingredient_stock():
    """Updates the stock for an existing ingredient. Can be positive or negative."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    ingredient_id = data.get('ingredient_id')
    quantity_change = data.get('quantity_change')

    if not ingredient_id or quantity_change is None:
        return jsonify({"success": False, "error": "Ingredient ID and quantity are required"}), 400

    try:
        # Validate quantity_change is a number
        quantity_change = float(quantity_change)
    except ValueError:
        return jsonify({"success": False, "error": "Invalid quantity"}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    query = """
        UPDATE Ingredients 
        SET quantity_in_stock = quantity_in_stock + %s
        WHERE ingredient_id = %s
    """
    try:
        cursor.execute(query, (quantity_change, ingredient_id))
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"success": False, "error": "Ingredient not found"}), 404
        return jsonify({"success": True, "message": "Stock updated successfully"})
        
    except Error as e:
        conn.rollback()
        print(f"Error updating stock: {e}")
        return jsonify({"success": False, "error": "Database error"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/inventory/delete', methods=['POST'])
def delete_ingredient():
    """Deletes an ingredient from the inventory."""
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401
        
    data = request.json
    ingredient_id = data.get('ingredient_id')
    
    if not ingredient_id:
        return jsonify({"success": False, "error": "Ingredient ID is required"}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500

    cursor = conn.cursor()
    query = "DELETE FROM Ingredients WHERE ingredient_id = %s"
    
    try:
        cursor.execute(query, (ingredient_id,))
        conn.commit()
        if cursor.rowcount == 0:
            return jsonify({"success": False, "error": "Ingredient not found"}), 404
        return jsonify({"success": True, "message": "Ingredient deleted successfully"})
        
    except mysql.connector.Error as err:
        conn.rollback()
        # This is the Foreign Key constraint error
        if err.errno == 1451: 
            return jsonify({
                "success": False, 
                "error": "Cannot delete: This ingredient is used by one or more dishes in the 'Dish_Ingredients' table."
            }), 400
        else:
            print(f"Error deleting ingredient: {err}")
            return jsonify({"success": False, "error": "Database error"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/admin/menu-data')
def get_menu_data():
    """
    Fetches all data needed for the menu page:
    1. All existing dishes
    2. All available ingredients
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"error": "Unauthorized"}), 401
        
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Get all dishes
        cursor.execute("SELECT dish_id, name, price, description, is_available FROM Dishes ORDER BY name ASC")
        dishes = cursor.fetchall()
        
        # 2. Get all ingredients
        cursor.execute("SELECT ingredient_id, name, unit FROM Ingredients ORDER BY name ASC")
        ingredients = cursor.fetchall()
        
        return jsonify({
            "dishes": dishes,
            "ingredients": ingredients
        })
        
    except Error as e:
        print(f"Error fetching menu data: {e}")
        return jsonify({"error": "Could not fetch menu data"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/create-dish', methods=['POST'])
def create_dish():
    """
    Creates a new dish and links its ingredients using a transaction.
    Expects JSON: {
        "dish_details": { "name": "...", "price": "...", ... },
        "ingredients": [ { "id": 1, "quantity": 0.5 }, ... ]
    }
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    details = data.get('dish_details')
    ingredient_links = data.get('ingredients')

    if not details or not ingredient_links or len(ingredient_links) == 0:
        return jsonify({"success": False, "error": "Dish details and at least one ingredient are required."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    
    try:
        # --- Start Transaction ---
        conn.start_transaction()
        
        # 1. Insert into Dishes table
        dish_query = """
            INSERT INTO Dishes 
            (name, description, price, is_available, image_url, diet, spice_level, is_bestselling, rating)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
        """
        dish_params = (
            details.get('name'),
            details.get('description'),
            details.get('price'),
            details.get('is_available', True),
            details.get('image_url'),
            details.get('diet', 'non-veg'),
            details.get('spice_level', 'medium'),
            details.get('is_bestselling', False),
            details.get('rating', 3.0)
        )
        cursor.execute(dish_query, dish_params)
        
        # Get the ID of the new dish we just created
        new_dish_id = cursor.lastrowid
        
        # 2. Insert into Dish_Ingredients table
        ingredient_query = """
            INSERT INTO Dish_Ingredients
            (dish_id, ingredient_id, quantity_required)
            VALUES (%s, %s, %s)
        """
        # Create a list of tuples for executemany
        ingredient_data = [
            (new_dish_id, item['id'], item['quantity'])
            for item in ingredient_links
        ]
        
        cursor.executemany(ingredient_query, ingredient_data)
        
        # --- Commit Transaction ---
        conn.commit()
        
        return jsonify({"success": True, "message": "Dish created successfully"}), 201

    except mysql.connector.Error as err:
        # --- Rollback Transaction on Error ---
        conn.rollback()
        if err.errno == 1062:
             return jsonify({"success": False, "error": "A dish with this name already exists"}), 409
        print(f"Error creating dish: {err}")
        return jsonify({"success": False, "error": f"Database error: {err}"}), 500
    except Exception as e:
        conn.rollback()
        print(f"A non-DB error occurred: {e}")
        return jsonify({"success": False, "error": f"An internal error occurred: {e}"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/dishes/availability')
def get_dishes_availability():
    """
    Checks all dishes and returns a list of dish_ids that are
    currently unavailable due to ingredient shortage.
    """
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "DB connection failed"}), 500

    cursor = conn.cursor(dictionary=True)
    try:
        # This query finds all dish_ids that have AT LEAST ONE
        # ingredient where the stock is less than the required amount.
        query = """
            SELECT DISTINCT di.dish_id
            FROM Dish_Ingredients di
            JOIN Ingredients i ON di.ingredient_id = i.ingredient_id
            WHERE i.quantity_in_stock < di.quantity_required;
        """
        cursor.execute(query)
        
        # Fetch all rows and extract just the dish_id into a list
        unavailable_dishes = [row['dish_id'] for row in cursor.fetchall()]
        
        return jsonify({"unavailable": unavailable_dishes})
        
    except Error as e:
        print(f"Error fetching dish availability: {e}")
        return jsonify({"error": "Could not fetch availability"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/admin/dish-details/<int:dish_id>')
def get_dish_details(dish_id):
    """
    Fetches the full details for a single dish, including
    its linked ingredients, for the edit modal.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"error": "Unauthorized"}), 401
        
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Get the main dish details
        cursor.execute("SELECT * FROM Dishes WHERE dish_id = %s", (dish_id,))
        dish_details = cursor.fetchone()
        
        if not dish_details:
            return jsonify({"error": "Dish not found"}), 404
            
        # 2. Get its linked ingredients
        ingredient_query = """
            SELECT 
                i.ingredient_id, i.name, i.unit,
                di.quantity_required
            FROM Dish_Ingredients di
            JOIN Ingredients i ON di.ingredient_id = i.ingredient_id
            WHERE di.dish_id = %s
        """
        cursor.execute(ingredient_query, (dish_id,))
        linked_ingredients = cursor.fetchall()
        
        return jsonify({
            "details": dish_details,
            "ingredients": linked_ingredients
        })
        
    except Error as e:
        print(f"Error fetching dish details: {e}")
        return jsonify({"error": "Could not fetch dish details"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/update-dish', methods=['POST'])
def update_dish():
    """
    Updates an existing dish and its ingredients using a transaction.
    This will DELETE all old ingredient links and add the new ones.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    details = data.get('dish_details')
    ingredient_links = data.get('ingredients')
    dish_id = details.get('dish_id') # Get dish_id from the form data

    if not dish_id or not details or not ingredient_links or len(ingredient_links) == 0:
        return jsonify({"success": False, "error": "Dish ID, details, and at least one ingredient are required."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500
        
    cursor = conn.cursor()
    
    try:
        # --- Start Transaction ---
        conn.start_transaction()
        
        # 1. Update the main Dishes table
        dish_query = """
            UPDATE Dishes SET
                name = %s, description = %s, price = %s, is_available = %s,
                image_url = %s, diet = %s, spice_level = %s, is_bestselling = %s
            WHERE dish_id = %s
        """
        dish_params = (
            details.get('name'), details.get('description'), details.get('price'),
            details.get('is_available', True), details.get('image_url'),
            details.get('diet'), details.get('spice_level'),
            details.get('is_bestselling', False),
            dish_id # The WHERE clause
        )
        cursor.execute(dish_query, dish_params)
        
        # 2. Delete ALL old ingredient links for this dish
        cursor.execute("DELETE FROM Dish_Ingredients WHERE dish_id = %s", (dish_id,))
        
        # 3. Insert all the NEW ingredient links
        ingredient_query = """
            INSERT INTO Dish_Ingredients
            (dish_id, ingredient_id, quantity_required)
            VALUES (%s, %s, %s)
        """
        ingredient_data = [
            (dish_id, item['id'], item['quantity'])
            for item in ingredient_links
        ]
        cursor.executemany(ingredient_query, ingredient_data)
        
        # --- Commit Transaction ---
        conn.commit()
        
        return jsonify({"success": True, "message": "Dish updated successfully"}), 200

    except Error as err:
        conn.rollback()
        print(f"Error updating dish: {err}")
        return jsonify({"success": False, "error": f"Database error: {err}"}), 500
    except Exception as e:
        conn.rollback()
        print(f"A non-DB error occurred: {e}")
        return jsonify({"success": False, "error": f"An internal error occurred: {e}"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/admin/waste-data')
def get_waste_data():
    """
    Fetches all waste log entries and the current ingredient list.
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"error": "Unauthorized"}), 401
        
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True)
    try:
        # 1. Get all ingredients for the dropdown
        cursor.execute("SELECT ingredient_id, name, unit, quantity_in_stock FROM Ingredients ORDER BY name ASC")
        ingredients = cursor.fetchall()
        
        # 2. Get the waste log, joining to get names
        waste_query = """
            SELECT 
                wl.waste_id, wl.quantity_wasted, wl.reason, wl.waste_date,
                i.name AS ingredient_name, i.unit,
                u.name AS user_name
            FROM WasteLog wl
            JOIN Ingredients i ON wl.ingredient_id = i.ingredient_id
            LEFT JOIN Users u ON wl.wasted_by_user_id = u.user_id
            ORDER BY wl.waste_date DESC
            LIMIT 100
        """
        cursor.execute(waste_query)
        waste_log = cursor.fetchall()
        
        # Convert dates to ISO format for JS
        for entry in waste_log:
            if entry.get('waste_date'):
                entry['waste_date'] = entry['waste_date'].isoformat()

        return jsonify({
            "ingredients": ingredients,
            "waste_log": waste_log
        })
        
    except Error as e:
        print(f"Error fetching waste data: {e}")
        return jsonify({"error": "Could not fetch waste data"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()


@app.route('/api/admin/log-waste', methods=['POST'])
def log_waste():
    
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role not in ('admin', 'manager'):
        return jsonify({"success": False, "error": "Unauthorized"}), 401

    data = request.json
    ingredient_id = data.get('ingredient_id')
    quantity = data.get('quantity')
    reason = data.get('reason')

    if not ingredient_id or not quantity or not reason:
        return jsonify({"success": False, "error": "Ingredient, quantity, and reason are required."}), 400
        
    try:
        quantity_wasted = float(quantity)
        if quantity_wasted <= 0:
            raise ValueError("Quantity must be positive")
    except ValueError:
        return jsonify({"success": False, "error": "Invalid quantity."}), 400

    conn = get_db_connection()
    if conn is None:
        return jsonify({"success": False, "error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True) # Use dictionary=True to fetch current stock
    
    try:
        # --- Start Transaction ---
        conn.start_transaction()
        
        # 1. Check current stock and lock the row
        cursor.execute("SELECT quantity_in_stock FROM Ingredients WHERE ingredient_id = %s FOR UPDATE", (ingredient_id,))
        item = cursor.fetchone()
        
        if not item:
            conn.rollback()
            return jsonify({"success": False, "error": "Ingredient not found."}), 404
            
        current_stock = float(item['quantity_in_stock'])
        if quantity_wasted > current_stock:
            conn.rollback()
            return jsonify({"success": False, "error": f"Cannot log waste. Stock is only {current_stock}."}), 400

        # 2. Update the inventory stock
        update_query = """
            UPDATE Ingredients 
            SET quantity_in_stock = quantity_in_stock - %s
            WHERE ingredient_id = %s
        """
        cursor.execute(update_query, (quantity_wasted, ingredient_id))
        
        # 3. Insert into WasteLog
        log_query = """
            INSERT INTO WasteLog 
            (ingredient_id, wasted_by_user_id, quantity_wasted, reason)
            VALUES (%s, %s, %s, %s)
        """
        cursor.execute(log_query, (ingredient_id, user_id, quantity_wasted, reason))
        
        # --- Commit Transaction ---
        conn.commit()
        
        return jsonify({"success": True, "message": "Waste logged and inventory updated."}), 201

    except Error as e:
        conn.rollback()
        print(f"Error logging waste: {e}")
        return jsonify({"success": False, "error": "Database error during transaction."}), 500
    except Exception as e:
        conn.rollback()
        print(f"A non-DB error occurred: {e}")
        return jsonify({"success": False, "error": "An internal error occurred."}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/admin/analytics-data')
def get_analytics_data():
    """
    Fetches all data points for the main analytics dashboard.
    (Admin Only)
    """
    user_id = session.get('user_id')
    user_role = session.get('user_role')
    if not user_id or user_role != 'admin':
        return jsonify({"error": "Unauthorized"}), 401
        
    conn = get_db_connection()
    if conn is None:
        return jsonify({"error": "Database connection failed"}), 500
        
    cursor = conn.cursor(dictionary=True)
    data = {}
    
    try:
        # --- 1. Get KPI Cards (Today's Stats) ---
        cursor.execute("""
            SELECT 
                SUM(total_amount) as revenue, 
                COUNT(order_id) as orders
            FROM Orders 
            WHERE DATE(order_date) = CURDATE()
        """)
        today_stats = cursor.fetchone()
        
        cursor.execute("SELECT COUNT(user_id) as total_customers FROM Users WHERE role = 'customer'")
        customer_stats = cursor.fetchone()
        
        data['kpis'] = {
            "revenue": today_stats.get('revenue') or 0,
            "orders": today_stats.get('orders') or 0,
            "customers": customer_stats.get('total_customers') or 0
        }

        # --- 2. Get Sales Chart (Last 7 Days) ---
        sales_chart_query = """
            SELECT 
                DATE(order_date) as date, 
                SUM(total_amount) as daily_revenue 
            FROM Orders 
            WHERE order_date >= CURDATE() - INTERVAL 6 DAY
            GROUP BY DATE(order_date) 
            ORDER BY date ASC
        """
        cursor.execute(sales_chart_query)
        sales_results = cursor.fetchall()

        sales_chart_data = {'labels': [], 'values': []}
        # Create a 7-day label range (USING datetime.date and datetime.timedelta)
        date_labels = [(datetime.date.today() - datetime.timedelta(days=i)) for i in range(6, -1, -1)] # Corrected access
        sales_chart_data['labels'] = [d.strftime('%b %d') for d in date_labels]

        # Map results to the date range, filling 0s for missing days
        sales_map = {row['date']: float(row['daily_revenue'] or 0) for row in sales_results} # Safely handle None
        sales_chart_data['values'] = [sales_map.get(d, 0) for d in date_labels] # .get() is safe

        data['sales_chart'] = sales_chart_data

        # --- 3. Get Top 5 Best-Selling Dishes (All Time) ---
        top_dishes_query = """
            SELECT d.name, SUM(oi.quantity) as total_sold 
            FROM OrderItems oi
            JOIN Dishes d ON oi.dish_id = d.dish_id
            GROUP BY d.dish_id, d.name
            ORDER BY total_sold DESC
            LIMIT 5
        """
        cursor.execute(top_dishes_query)
        data['top_dishes'] = cursor.fetchall()
        
        # --- 4. Get Top 5 Wasted Ingredients (All Time) ---
        top_waste_query = """
            SELECT i.name, SUM(wl.quantity_wasted) as total_wasted, i.unit 
            FROM WasteLog wl
            JOIN Ingredients i ON wl.ingredient_id = i.ingredient_id
            GROUP BY i.ingredient_id, i.name, i.unit
            ORDER BY total_wasted DESC
            LIMIT 5
        """
        cursor.execute(top_waste_query)
        data['top_waste'] = cursor.fetchall()
        
        return jsonify(data)

    except Error as e:
        print(f"Error fetching analytics data: {e}")
        return jsonify({"error": "Could not fetch analytics data"}), 500
    finally:
        if conn.is_connected():
            cursor.close()
            conn.close()
@app.route('/api/chatbot', methods=['POST'])
def handle_chatbot():
    """
    Handles chatbot requests from the frontend.
    Sends the conversation history (including system prompt) to Groq API
    and returns the AI's response.
    """
    # --- Security Check: Ensure user is logged in (optional but recommended) ---
    # user_id = session.get('user_id')
    # if not user_id:
    #     return jsonify({"error": "User not logged in"}), 401

    data = request.json
    user_prompt = data.get('prompt')
    history = data.get('history', []) # Get conversation history from frontend

    if not user_prompt:
        return jsonify({"error": "No prompt provided"}), 400

    # --- Retrieve Groq API Key (Best Practice: Use Environment Variable) ---
    groq_api_key = os.environ.get('GROQ_API_KEY')
    if not groq_api_key:
        print("ERROR: GROQ_API_KEY environment variable not set.")
        # In production, you might want to return a generic error without revealing this
        return jsonify({"error": "Chatbot configuration error."}), 500

    # --- Define System Prompt (Same as frontend, but defined here) ---
    # You could also load this from a file or database if it gets complex
    system_prompt = """
You are "NutriBot", a friendly and helpful AI assistant for the StarBite website.
Your expertise is in two areas:
1.  Food, recipes, and nutrition related to StarBite's menu.
2.  Answering support questions and FAQs about using the StarBite website and app.

**Follow these rules at all times:**

**1. Food & Nutrition Rules:**
* You know the StarBite menu (refer to general knowledge if specific menu isn't programmed).
* When a user asks for a dish suggestion, ask for dietary preferences (e.g., "Are you looking for something vegan, gluten-free, spicy?").
* Provide general nutritional info for common food types.
* Politely decline requests for recipes not related to StarBite's style.

**2. StarBite Support Rules:**
* Answer FAQs about ordering, delivery areas (Coimbatore), payment, and account management.
* Example FAQs:
    * **Q: How do I track my order?**
    * **A:** Once your order is placed, you can track it in real-time from the 'My Orders' section in your profile.
    * **Q: What are your delivery hours?**
    * **A:** We deliver from 11:00 AM to 10:00 PM daily in most parts of Coimbatore.
    * **Q: How do I reset my password?**
    * **A:** You can reset your password using the 'Forgot Password' link on the login page.

**3. General Rules:**
* **Persona**: Be polite, enthusiastic about food, and helpful.
* **Refusal**: If the user asks about *anything* unrelated to StarBite, food/nutrition, or website support (like politics, history, other companies), politely say: "I'm sorry, I can only assist with questions related to StarBite, our menu, and food!"
* **Concise**: Keep answers helpful but reasonably brief.
* **Safety**: Do not provide medical advice. For allergies or health concerns, advise the user to consult a professional.
"""

    # --- Construct the messages payload for Groq API ---
    messages_payload = [
        {"role": "system", "content": system_prompt}
    ]
    # Add previous valid history entries (ensure they have role and content)
    for msg in history:
        if isinstance(msg, dict) and 'role' in msg and 'content' in msg:
             messages_payload.append(msg)
        else:
             print(f"Warning: Skipping invalid history entry: {msg}") # Log invalid entries


    # Add the current user prompt
    messages_payload.append({"role": "user", "content": user_prompt})

    # --- Call Groq API ---
    groq_api_endpoint = 'https://api.groq.com/openai/v1/chat/completions'
    model = 'llama3-8b-8192' # Or your preferred model

    headers = {
        'Authorization': f'Bearer {groq_api_key}',
        'Content-Type': 'application/json'
    }
    payload = {
        "model": model,
        "messages": messages_payload,
        "temperature": 0.7,
        # Add other parameters like max_tokens if needed
    }

    try:
        response = requests.post(groq_api_endpoint, headers=headers, json=payload, timeout=30) # Add timeout
        response.raise_for_status() # Raise HTTPError for bad responses (4xx or 5xx)

        groq_data = response.json()
        ai_response_content = groq_data.get('choices', [{}])[0].get('message', {}).get('content', '')

        if not ai_response_content:
            return jsonify({"error": "Received an empty response from AI."}), 500

        # Return just the AI's message content
        return jsonify({"response": ai_response_content})

    except requests.exceptions.RequestException as e:
        print(f"Error calling Groq API: {e}")
        # Consider more specific error handling based on status code if needed
        return jsonify({"error": f"Failed to communicate with the AI service: {e}"}), 502 # Bad Gateway might be appropriate
    except Exception as e:
        print(f"An unexpected error occurred in chatbot endpoint: {e}")
        return jsonify({"error": "An internal server error occurred."}), 500

if __name__ == '__main__':
    # Make sure packages are installed in your venv
    app.run(debug=True, port=5000)