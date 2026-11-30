"""
rag/fewshot_library.py - 50 hand-verified (question, SQL) pairs.

WHY THIS EXISTS (few-shot prompting)
    A small 3B model writes noticeably better SQL when you show it a few
    worked examples in the prompt. Instead of hard-coding the SAME examples
    for every question, we embed these questions and fetch the 3 most
    SIMILAR ones (see rag/fewshot.py). That is "dynamic few-shot retrieval".

EVERY SQL BELOW WAS RUN AGAINST data/store.db AND RETURNED ROWS WITHOUT
ERROR (see tests/test_rag.py). Do not edit them blindly.
"""

FEW_SHOT_EXAMPLES = [
    # ---- simple SELECT / WHERE -------------------------------------------
    {"question": "Show all customers from Mumbai.",
     "sql": "SELECT customer_id, first_name, last_name, city FROM customers WHERE city = 'Mumbai' LIMIT 100"},
    {"question": "How many customers do we have in total?",
     "sql": "SELECT COUNT(*) AS total_customers FROM customers"},
    {"question": "List the top 5 most expensive products.",
     "sql": "SELECT product_name, price FROM products ORDER BY price DESC LIMIT 5"},
    {"question": "Show all employees in the Sales department.",
     "sql": "SELECT employee_id, first_name, last_name, job_title, salary FROM employees WHERE department = 'Sales' LIMIT 100"},
    {"question": "List employees hired after 1 January 2023.",
     "sql": "SELECT employee_id, first_name, last_name, job_title, hire_date FROM employees WHERE hire_date > '2023-01-01' ORDER BY hire_date LIMIT 100"},
    {"question": "How many products are out of stock?",
     "sql": "SELECT COUNT(*) AS out_of_stock FROM products WHERE stock_quantity = 0"},
    {"question": "Show all failed payments.",
     "sql": "SELECT payment_id, order_id, method, amount, payment_date FROM payments WHERE status = 'Failed' LIMIT 100"},
    {"question": "Show customers from Maharashtra with Gold or Platinum loyalty tier.",
     "sql": "SELECT customer_id, first_name, last_name, city, loyalty_tier FROM customers WHERE state = 'Maharashtra' AND loyalty_tier IN ('Gold', 'Platinum') LIMIT 100"},

    # ---- JOINs ------------------------------------------------------------
    {"question": "Show all products with their category name and price.",
     "sql": "SELECT p.product_name, c.category_name, p.price FROM products p JOIN categories c ON p.category_id = c.category_id LIMIT 100"},
    {"question": "Show me the name of the employee who handled order number 5.",
     "sql": "SELECT e.first_name, e.last_name FROM employees e JOIN orders o ON e.employee_id = o.employee_id WHERE o.order_id = 5"},
    {"question": "Show order details with customer name, product name and quantity.",
     "sql": "SELECT o.order_id, c.first_name || ' ' || c.last_name AS customer_name, p.product_name, oi.quantity, oi.line_total FROM orders o JOIN customers c ON o.customer_id = c.customer_id JOIN order_items oi ON o.order_id = oi.order_id JOIN products p ON oi.product_id = p.product_id LIMIT 100"},
    {"question": "Which employee handled the most orders?",
     "sql": "SELECT e.employee_id, e.first_name, e.last_name, COUNT(o.order_id) AS orders_handled FROM employees e JOIN orders o ON e.employee_id = o.employee_id GROUP BY e.employee_id, e.first_name, e.last_name ORDER BY orders_handled DESC LIMIT 1"},
    {"question": "Show customers who have never placed an order.",
     "sql": "SELECT c.customer_id, c.first_name, c.last_name FROM customers c LEFT JOIN orders o ON c.customer_id = o.customer_id WHERE o.order_id IS NULL LIMIT 100"},
    {"question": "Find products that have never been ordered.",
     "sql": "SELECT p.product_id, p.product_name FROM products p LEFT JOIN order_items oi ON p.product_id = oi.product_id WHERE oi.item_id IS NULL LIMIT 100"},
    {"question": "Show product name, category and average rating for every product.",
     "sql": "SELECT p.product_name, c.category_name, ROUND(AVG(r.rating), 2) AS avg_rating FROM products p JOIN categories c ON p.category_id = c.category_id LEFT JOIN reviews r ON p.product_id = r.product_id GROUP BY p.product_id, p.product_name, c.category_name LIMIT 100"},

    # ---- Aggregations -----------------------------------------------------
    {"question": "What is the total revenue from delivered orders?",
     "sql": "SELECT ROUND(SUM(total_amount), 2) AS revenue FROM orders WHERE status = 'Delivered'"},
    {"question": "What is the average order value?",
     "sql": "SELECT ROUND(AVG(total_amount), 2) AS avg_order_value FROM orders"},
    {"question": "How many orders were cancelled?",
     "sql": "SELECT COUNT(*) AS cancelled_orders FROM orders WHERE status = 'Cancelled'"},
    {"question": "Show the number of orders for each status.",
     "sql": "SELECT status, COUNT(*) AS order_count FROM orders GROUP BY status ORDER BY order_count DESC"},
    {"question": "Show the number of reviews for each rating.",
     "sql": "SELECT rating, COUNT(*) AS num_reviews FROM reviews GROUP BY rating ORDER BY rating"},
    {"question": "Show average salary by department.",
     "sql": "SELECT department, ROUND(AVG(salary), 2) AS avg_salary FROM employees GROUP BY department ORDER BY avg_salary DESC"},
    {"question": "Which payment method is used the most often?",
     "sql": "SELECT method, COUNT(*) AS uses FROM payments GROUP BY method ORDER BY uses DESC LIMIT 1"},
    {"question": "How much revenue did successful UPI payments bring in?",
     "sql": "SELECT ROUND(SUM(amount), 2) AS total FROM payments WHERE method = 'UPI' AND status = 'Success'"},
    {"question": "What percentage of orders are delivered?",
     "sql": "SELECT ROUND(100.0 * SUM(CASE WHEN status = 'Delivered' THEN 1 ELSE 0 END) / COUNT(*), 2) AS delivered_pct FROM orders"},
    {"question": "Show the total discount given across all order items.",
     "sql": "SELECT ROUND(SUM(quantity * unit_price * discount_pct / 100.0), 2) AS total_discount FROM order_items"},

    # ---- GROUP BY + HAVING ------------------------------------------------
    {"question": "Find customers who placed more than 10 orders.",
     "sql": "SELECT c.customer_id, c.first_name, c.last_name, COUNT(o.order_id) AS order_count FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.customer_id, c.first_name, c.last_name HAVING COUNT(o.order_id) > 10 ORDER BY order_count DESC LIMIT 100"},
    {"question": "Show products whose average rating is below 2 stars.",
     "sql": "SELECT p.product_name, ROUND(AVG(r.rating), 2) AS avg_rating FROM products p JOIN reviews r ON p.product_id = r.product_id GROUP BY p.product_id, p.product_name HAVING AVG(r.rating) < 2 ORDER BY avg_rating LIMIT 100"},
    {"question": "Which categories have sold more than 10000 units?",
     "sql": "SELECT c.category_name, SUM(oi.quantity) AS units FROM categories c JOIN products p ON c.category_id = p.category_id JOIN order_items oi ON p.product_id = oi.product_id GROUP BY c.category_name HAVING SUM(oi.quantity) > 10000 ORDER BY units DESC"},

    # ---- Sorted "top N" ---------------------------------------------------
    {"question": "List the top 10 best selling products by units sold.",
     "sql": "SELECT p.product_name, SUM(oi.quantity) AS units_sold FROM order_items oi JOIN products p ON oi.product_id = p.product_id GROUP BY p.product_id, p.product_name ORDER BY units_sold DESC LIMIT 10"},
    {"question": "Show the top 5 customers by total spending.",
     "sql": "SELECT c.customer_id, c.first_name || ' ' || c.last_name AS customer_name, ROUND(SUM(o.total_amount), 2) AS total_spent FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.customer_id, customer_name ORDER BY total_spent DESC LIMIT 5"},
    {"question": "Show the top 5 products by revenue.",
     "sql": "SELECT p.product_name, ROUND(SUM(oi.line_total), 2) AS revenue FROM order_items oi JOIN products p ON oi.product_id = p.product_id GROUP BY p.product_id, p.product_name ORDER BY revenue DESC LIMIT 5"},
    {"question": "Which city has the most customers?",
     "sql": "SELECT city, COUNT(*) AS customers FROM customers GROUP BY city ORDER BY customers DESC LIMIT 1"},
    {"question": "List the 3 states with the most customers.",
     "sql": "SELECT state, COUNT(*) AS customers FROM customers GROUP BY state ORDER BY customers DESC LIMIT 3"},
    {"question": "Show the 3 cities with the lowest sales.",
     "sql": "SELECT c.city, ROUND(SUM(o.total_amount), 2) AS revenue FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.city ORDER BY revenue ASC LIMIT 3"},
    {"question": "List the 10 most recent orders.",
     "sql": "SELECT order_id, order_date, status, total_amount FROM orders ORDER BY order_date DESC LIMIT 10"},
    {"question": "Which brands have the most products?",
     "sql": "SELECT brand, COUNT(*) AS products FROM products GROUP BY brand ORDER BY products DESC LIMIT 10"},

    # ---- Date functions ---------------------------------------------------
    {"question": "How many orders were placed in 2024?",
     "sql": "SELECT COUNT(*) AS orders_2024 FROM orders WHERE STRFTIME('%Y', order_date) = '2024'"},
    {"question": "Show monthly sales totals for 2024.",
     "sql": "SELECT STRFTIME('%Y-%m', order_date) AS month, ROUND(SUM(total_amount), 2) AS revenue FROM orders WHERE STRFTIME('%Y', order_date) = '2024' GROUP BY month ORDER BY month"},
    {"question": "List the orders placed in November 2024.",
     "sql": "SELECT order_id, order_date, status, total_amount FROM orders WHERE STRFTIME('%Y-%m', order_date) = '2024-11' ORDER BY order_date LIMIT 100"},
    {"question": "Show total units sold per month in 2024.",
     "sql": "SELECT STRFTIME('%Y-%m', o.order_date) AS month, SUM(oi.quantity) AS units FROM orders o JOIN order_items oi ON o.order_id = oi.order_id WHERE STRFTIME('%Y', o.order_date) = '2024' GROUP BY month ORDER BY month"},
    {"question": "How many customers signed up in each year?",
     "sql": "SELECT STRFTIME('%Y', signup_date) AS year, COUNT(*) AS customers FROM customers GROUP BY year ORDER BY year"},
    {"question": "What is the busiest single day for orders?",
     "sql": "SELECT order_date, COUNT(*) AS orders FROM orders GROUP BY order_date ORDER BY orders DESC LIMIT 1"},

    # ---- Subqueries -------------------------------------------------------
    {"question": "What is the average number of items per order?",
     "sql": "SELECT ROUND(AVG(item_count), 2) AS avg_items_per_order FROM (SELECT order_id, COUNT(*) AS item_count FROM order_items GROUP BY order_id)"},
    {"question": "How many orders per month on average in 2024?",
     "sql": "SELECT ROUND(AVG(cnt), 2) AS avg_orders_per_month FROM (SELECT STRFTIME('%Y-%m', order_date) AS m, COUNT(*) AS cnt FROM orders WHERE STRFTIME('%Y', order_date) = '2024' GROUP BY m)"},
    {"question": "Which customers ordered the most expensive product?",
     "sql": "SELECT DISTINCT c.customer_id, c.first_name, c.last_name FROM customers c JOIN orders o ON c.customer_id = o.customer_id JOIN order_items oi ON o.order_id = oi.order_id WHERE oi.product_id = (SELECT product_id FROM products ORDER BY price DESC LIMIT 1) LIMIT 100"},
    {"question": "Show customers whose total spending is above the overall average order value.",
     "sql": "SELECT c.customer_id, c.first_name, c.last_name, ROUND(SUM(o.total_amount), 2) AS total_spent FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.customer_id, c.first_name, c.last_name HAVING SUM(o.total_amount) > (SELECT AVG(total_amount) FROM orders) ORDER BY total_spent DESC LIMIT 100"},

    # ---- Business / analytics --------------------------------------------
    {"question": "Show total sales per category.",
     "sql": "SELECT c.category_name, ROUND(SUM(oi.line_total), 2) AS sales FROM categories c JOIN products p ON c.category_id = p.category_id JOIN order_items oi ON p.product_id = oi.product_id GROUP BY c.category_name ORDER BY sales DESC"},
    {"question": "Which category is the most popular by units sold?",
     "sql": "SELECT c.category_name, SUM(oi.quantity) AS units FROM categories c JOIN products p ON c.category_id = p.category_id JOIN order_items oi ON p.product_id = oi.product_id GROUP BY c.category_name ORDER BY units DESC LIMIT 1"},
    {"question": "Show sales by state.",
     "sql": "SELECT c.state, ROUND(SUM(o.total_amount), 2) AS revenue FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.state ORDER BY revenue DESC"},
    {"question": "Show order count and revenue by loyalty tier.",
     "sql": "SELECT c.loyalty_tier, COUNT(DISTINCT o.order_id) AS orders, ROUND(SUM(o.total_amount), 2) AS revenue FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.loyalty_tier ORDER BY revenue DESC"},
    {"question": "Show the average order value for each city.",
     "sql": "SELECT c.city, ROUND(AVG(o.total_amount), 2) AS avg_order_value FROM customers c JOIN orders o ON c.customer_id = o.customer_id GROUP BY c.city ORDER BY avg_order_value DESC LIMIT 100"},
    {"question": "What is the profit per category?",
     "sql": "SELECT c.category_name, ROUND(SUM(oi.line_total) - SUM(oi.quantity * p.cost_price), 2) AS profit FROM categories c JOIN products p ON c.category_id = p.category_id JOIN order_items oi ON p.product_id = oi.product_id GROUP BY c.category_name ORDER BY profit DESC"},
    {"question": "Show the top 5 highest rated products with at least 5 reviews.",
     "sql": "SELECT p.product_name, ROUND(AVG(r.rating), 2) AS avg_rating, COUNT(*) AS reviews FROM products p JOIN reviews r ON p.product_id = r.product_id GROUP BY p.product_id, p.product_name HAVING COUNT(*) >= 5 ORDER BY avg_rating DESC, reviews DESC LIMIT 5"},
]
