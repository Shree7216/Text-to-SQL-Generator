import sqlite3
import os

DB_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'store.db')

def create_database():
    if os.path.exists(DB_PATH):
        os.remove(DB_PATH)
        print("Old database removed.")

    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    cursor.execute('''
    CREATE TABLE categories (
        category_id INTEGER PRIMARY KEY AUTOINCREMENT,
        category_name TEXT NOT NULL,
        description TEXT
    )''')

    cursor.execute('''
    CREATE TABLE products (
        product_id INTEGER PRIMARY KEY AUTOINCREMENT,
        product_name TEXT NOT NULL,
        category_id INTEGER,
        price REAL NOT NULL,
        stock_quantity INTEGER DEFAULT 0,
        FOREIGN KEY (category_id) REFERENCES categories(category_id)
    )''')

    cursor.execute('''
    CREATE TABLE customers (
        customer_id INTEGER PRIMARY KEY AUTOINCREMENT,
        first_name TEXT NOT NULL,
        last_name TEXT NOT NULL,
        email TEXT,
        city TEXT,
        phone TEXT
    )''')

    cursor.execute('''
    CREATE TABLE employees (
        employee_id INTEGER PRIMARY KEY AUTOINCREMENT,
        first_name TEXT NOT NULL,
        last_name TEXT NOT NULL,
        job_title TEXT,
        salary REAL,
        hire_date TEXT
    )''')

    cursor.execute('''
    CREATE TABLE orders (
        order_id INTEGER PRIMARY KEY AUTOINCREMENT,
        customer_id INTEGER,
        employee_id INTEGER,
        order_date TEXT NOT NULL,
        total_amount REAL DEFAULT 0,
        status TEXT DEFAULT 'Completed',
        FOREIGN KEY (customer_id) REFERENCES customers(customer_id),
        FOREIGN KEY (employee_id) REFERENCES employees(employee_id)
    )''')

    cursor.execute('''
    CREATE TABLE order_items (
        item_id INTEGER PRIMARY KEY AUTOINCREMENT,
        order_id INTEGER,
        product_id INTEGER,
        quantity INTEGER NOT NULL,
        unit_price REAL NOT NULL,
        FOREIGN KEY (order_id) REFERENCES orders(order_id),
        FOREIGN KEY (product_id) REFERENCES products(product_id)
    )''')

    categories = [
        ("Electronics", "Electronic devices and gadgets"),
        ("Clothing", "Apparel and accessories"),
        ("Books", "Books and stationery"),
        ("Home & Kitchen", "Household items and kitchenware")
    ]
    cursor.executemany("INSERT INTO categories (category_name, description) VALUES (?, ?)", categories)

    products = [
        ("Laptop Pro 15", 1, 79999.99, 25),
        ("Wireless Mouse", 1, 1299.99, 150),
        ("USB-C Headphones", 1, 5999.99, 80),
        ("Smartphone X12", 1, 49999.99, 60),
        ("Cotton T-Shirt", 2, 799.99, 300),
        ("Denim Jeans", 2, 2499.99, 120),
        ("Winter Jacket", 2, 4999.99, 45),
        ("Python Programming Book", 3, 899.99, 90),
        ("Data Science Guide", 3, 1499.99, 60),
        ("Cooker (3L)", 4, 3499.99, 35),
        ("Coffee Maker", 4, 6999.99, 20),
        ("Blender", 4, 2299.99, 50)
    ]
    cursor.executemany("INSERT INTO products (product_name, category_id, price, stock_quantity) VALUES (?, ?, ?, ?)", products)

    customers = [
        ("Rahul", "Sharma", "rahul@example.com", "Mumbai", "9876543210"),
        ("Priya", "Patel", "priya@example.com", "Delhi", "9988776655"),
        ("Amit", "Kumar", "amit@example.com", "Bangalore", "9123456780"),
        ("Sneha", "Verma", "sneha@example.com", "Chennai", "9012345678"),
        ("Vikram", "Singh", "vikram@example.com", "Kolkata", "9871234560"),
        ("Anjali", "Mehta", "anjali@example.com", "Pune", "9900112233"),
        ("Karan", "Joshi", "karan@example.com", "Ahmedabad", "9811223344")
    ]
    cursor.executemany("INSERT INTO customers (first_name, last_name, email, city, phone) VALUES (?, ?, ?, ?, ?)", customers)

    employees = [
        ("Rajesh", "Gupta", "Store Manager", 75000.00, "2020-03-15"),
        ("Meera", "Desai", "Sales Executive", 35000.00, "2021-07-01"),
        ("Arjun", "Rao", "Sales Executive", 32000.00, "2022-01-10"),
        ("Neha", "Bose", "Accountant", 45000.00, "2021-02-20"),
        ("Sameer", "Nair", "Warehouse Staff", 28000.00, "2022-09-05")
    ]
    cursor.executemany("INSERT INTO employees (first_name, last_name, job_title, salary, hire_date) VALUES (?, ?, ?, ?, ?)", employees)

    orders = [
        (1, 2, "2024-01-15", 86299.98, "Completed"),
        (2, 3, "2024-01-18", 5799.98, "Completed"),
        (3, 2, "2024-02-02", 52499.98, "Completed"),
        (4, 3, "2024-02-10", 1599.98, "Completed"),
        (5, 2, "2024-02-20", 11499.98, "Completed"),
        (1, 3, "2024-03-05", 7499.98, "Pending"),
        (6, 2, "2024-03-12", 9999.97, "Completed"),
        (7, 3, "2024-03-18", 33999.97, "Completed"),
        (2, 2, "2024-04-01", 2399.97, "Completed"),
        (4, 3, "2024-04-10", 10799.98, "Completed")
    ]
    cursor.executemany("INSERT INTO orders (customer_id, employee_id, order_date, total_amount, status) VALUES (?, ?, ?, ?, ?)", orders)

    order_items = [
        (1, 1, 1, 79999.99),
        (1, 2, 1, 1299.99),
        (1, 3, 1, 5999.99),
        (2, 5, 2, 799.99),
        (2, 8, 1, 899.99),
        (2, 6, 1, 2499.99),
        (3, 4, 1, 49999.99),
        (3, 10, 1, 3499.99),
        (3, 9, 1, 1499.99),
        (4, 5, 2, 799.99),
        (5, 7, 1, 4999.99),
        (5, 11, 1, 6999.99),
        (6, 3, 1, 5999.99),
        (6, 12, 1, 2299.99),
        (7, 6, 2, 2499.99),
        (7, 9, 1, 1499.99),
        (7, 10, 1, 3499.99),
        (7, 8, 1, 899.99),
        (7, 5, 1, 799.99),
        (8, 1, 1, 79999.99),
        (8, 2, 1, 1299.99),
        (9, 12, 1, 2299.99),
        (9, 5, 1, 799.99),
        (10, 4, 1, 49999.99),
        (10, 3, 1, 5999.99)
    ]
    cursor.executemany("INSERT INTO order_items (order_id, product_id, quantity, unit_price) VALUES (?, ?, ?, ?)", order_items)

    conn.commit()
    conn.close()
    print(f"\nDatabase created successfully at: {DB_PATH}")
    print("\nDatabase Schema:")
    print("  - categories (category_id, category_name, description)")
    print("  - products (product_id, product_name, category_id, price, stock_quantity)")
    print("  - customers (customer_id, first_name, last_name, email, city, phone)")
    print("  - employees (employee_id, first_name, last_name, job_title, salary, hire_date)")
    print("  - orders (order_id, customer_id, employee_id, order_date, total_amount, status)")
    print("  - order_items (item_id, order_id, product_id, quantity, unit_price)")

if __name__ == "__main__":
    create_database()
