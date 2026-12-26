"""Initial catalog, inserted on startup for any product_id that is not in the database yet."""

_PRODUCTS = [
    ("P1001", "MacBook Pro 14\"", "electronics", 1999, 5, 4.8, "💻", "M3 chip, 16GB RAM, 512GB SSD.", {"RAM": "16GB", "Storage": "512GB SSD", "Processor": "M3"}),
    ("P1002", "Dell XPS 13 Laptop", "electronics", 1199, 8, 4.5, "💻", "Ultra-portable laptop with a 13.4\" display.", {"RAM": "16GB", "Storage": "512GB SSD", "Processor": "Intel Core Ultra 7"}),
    ("P1003", "iPhone 15", "electronics", 899, 20, 4.7, "📱", "6.1\" display, 128GB, dual camera.", {"Storage": "128GB", "Camera": "48MP", "Display": "6.1\""}),
    ("P1004", "Wireless Headphones", "electronics", 249, 1, 4.4, "🎧", "Noise cancelling, 30 hour battery. Limited stock.", {"Battery": "30h", "Connectivity": "Bluetooth 5.3"}),
    ("P2001", "Designing Data-Intensive Applications", "books", 45, 40, 4.9, "📘", "The big ideas behind reliable, scalable systems.", {"Author": "Martin Kleppmann", "ISBN": "978-1449373320", "Publisher": "O'Reilly"}),
    ("P2002", "System Design Interview", "books", 35, 30, 4.6, "📗", "An insider's guide to system design interviews.", {"Author": "Alex Xu", "Pages": "322"}),
    ("P2003", "Clean Code", "books", 30, 25, 4.5, "📙", "A handbook of agile software craftsmanship.", {"Author": "Robert C. Martin", "Pages": "464"}),
    ("P3001", "Cotton T-Shirt", "clothing", 19, 100, 4.1, "👕", "Soft 100% cotton crew neck.", {"Size": "M", "Color": "Navy", "Material": "Cotton"}),
    ("P3002", "Running Shoes", "clothing", 89, 35, 4.3, "👟", "Lightweight shoes for daily runs.", {"Size": "42", "Color": "Black", "Material": "Mesh"}),
    ("P3003", "Winter Jacket", "clothing", 129, 12, 4.2, "🧥", "Water resistant, insulated jacket.", {"Size": "L", "Color": "Green", "Material": "Polyester"}),
    ("P4001", "Coffee Maker", "home", 79, 18, 4.0, "☕", "Programmable 12-cup coffee maker.", {"Capacity": "12 cups", "Power": "900W"}),
    ("P4002", "Desk Lamp", "home", 25, 50, 4.2, "💡", "LED desk lamp with adjustable brightness.", {"Power": "10W", "Color": "White"}),

    ("P1005", "Samsung Galaxy S24", "electronics", 799, 25, 4.5, "📱", "6.2\" AMOLED display, 256GB, triple camera.", {"Storage": "256GB", "Camera": "50MP", "Display": "6.2\""}),
    ("P1006", "Sony WH-1000XM5 Headphones", "electronics", 349, 14, 4.7, "🎧", "Industry leading noise cancellation.", {"Battery": "30h", "Connectivity": "Bluetooth 5.2"}),
    ("P1007", "iPad Air", "electronics", 599, 18, 4.6, "📱", "10.9\" tablet with the M2 chip.", {"Storage": "128GB", "Display": "10.9\"", "Processor": "M2"}),
    ("P1008", "Apple Watch SE", "electronics", 249, 30, 4.4, "⌚", "Fitness and sleep tracking smartwatch.", {"Case": "40mm", "Battery": "18h"}),
    ("P1009", "Logitech MX Master 3S Mouse", "electronics", 99, 60, 4.8, "🖱️", "Ergonomic wireless mouse with silent clicks.", {"DPI": "8000", "Connectivity": "Bluetooth / USB receiver"}),
    ("P1010", "Mechanical Keyboard", "electronics", 129, 45, 4.5, "⌨️", "Hot-swappable switches, RGB backlight.", {"Layout": "75%", "Switch": "Brown"}),
    ("P1011", "27\" 4K Monitor", "electronics", 429, 9, 4.4, "🖥️", "IPS panel, 60Hz, USB-C power delivery.", {"Resolution": "3840x2160", "Panel": "IPS"}),
    ("P1012", "Bluetooth Speaker", "electronics", 59, 80, 4.2, "🔊", "Waterproof portable speaker, 12 hour battery.", {"Battery": "12h", "Rating": "IP67"}),
    ("P1013", "GoPro HERO12", "electronics", 349, 3, 4.5, "📷", "Waterproof 5.3K action camera.", {"Video": "5.3K60", "Waterproof": "10m"}),
    ("P1014", "Canon EOS R50 Camera", "electronics", 679, 6, 4.6, "📷", "Compact mirrorless camera with 4K video.", {"Sensor": "24.2MP APS-C", "Video": "4K"}),
    ("P1015", "PlayStation 5", "electronics", 499, 2, 4.9, "🎮", "Next-gen console with an ultra-high speed SSD.", {"Storage": "825GB SSD", "Output": "4K 120Hz"}),
    ("P1016", "Portable SSD 1TB", "electronics", 89, 70, 4.7, "💾", "Pocket-sized USB-C solid state drive.", {"Capacity": "1TB", "Speed": "1050MB/s"}),

    ("P2004", "The Pragmatic Programmer", "books", 40, 35, 4.7, "📕", "Your journey to mastery, 20th anniversary edition.", {"Author": "David Thomas, Andrew Hunt", "Pages": "352"}),
    ("P2005", "Atomic Habits", "books", 18, 120, 4.8, "📘", "An easy and proven way to build good habits.", {"Author": "James Clear", "Pages": "320"}),
    ("P2006", "Deep Work", "books", 16, 80, 4.5, "📗", "Rules for focused success in a distracted world.", {"Author": "Cal Newport", "Pages": "304"}),
    ("P2007", "The Phoenix Project", "books", 24, 22, 4.4, "📙", "A novel about IT, DevOps, and helping your business win.", {"Author": "Gene Kim", "Pages": "432"}),
    ("P2008", "Introduction to Algorithms", "books", 89, 15, 4.6, "📕", "The standard algorithms textbook (CLRS).", {"Author": "Thomas H. Cormen", "Pages": "1312"}),
    ("P2009", "Refactoring", "books", 47, 28, 4.5, "📘", "Improving the design of existing code.", {"Author": "Martin Fowler", "Pages": "448"}),
    ("P2010", "Thinking, Fast and Slow", "books", 17, 50, 4.4, "📗", "How two systems drive the way we think.", {"Author": "Daniel Kahneman", "Pages": "499"}),
    ("P2011", "Python Crash Course", "books", 33, 42, 4.6, "📙", "A hands-on, project-based introduction to programming.", {"Author": "Eric Matthes", "Pages": "552"}),
    ("P2012", "Building Microservices", "books", 52, 20, 4.5, "📘", "Designing fine-grained systems.", {"Author": "Sam Newman", "Pages": "612"}),

    ("P3004", "Denim Jeans", "clothing", 59, 40, 4.2, "👖", "Slim fit stretch denim.", {"Size": "32", "Color": "Blue", "Material": "Denim"}),
    ("P3005", "Hooded Sweatshirt", "clothing", 45, 55, 4.3, "🧥", "Warm fleece hoodie with front pocket.", {"Size": "M", "Color": "Grey", "Material": "Cotton blend"}),
    ("P3006", "Formal Shirt", "clothing", 39, 30, 4.1, "👔", "Wrinkle-free office shirt.", {"Size": "L", "Color": "White", "Material": "Cotton"}),
    ("P3007", "Summer Dress", "clothing", 49, 25, 4.4, "👗", "Lightweight floral dress.", {"Size": "S", "Color": "Floral", "Material": "Viscose"}),
    ("P3008", "Wool Scarf", "clothing", 24, 45, 4.2, "🧣", "Soft knitted winter scarf.", {"Color": "Red", "Material": "Wool"}),
    ("P3009", "Baseball Cap", "clothing", 15, 90, 4.0, "🧢", "Adjustable cotton cap.", {"Color": "Black", "Material": "Cotton"}),
    ("P3010", "Sports Socks (5 pack)", "clothing", 12, 150, 4.1, "🧦", "Cushioned socks for running and gym.", {"Size": "One size", "Pack": "5"}),
    ("P3011", "Everyday Sneakers", "clothing", 99, 28, 4.5, "👟", "Comfortable low-top sneakers.", {"Size": "43", "Color": "White", "Material": "Leather"}),
    ("P3012", "Rain Coat", "clothing", 69, 16, 4.1, "🧥", "Waterproof coat with a detachable hood.", {"Size": "L", "Color": "Yellow", "Material": "Nylon"}),

    ("P4003", "Air Fryer", "home", 89, 22, 4.5, "🍳", "4.2L air fryer with 8 presets.", {"Capacity": "4.2L", "Power": "1500W"}),
    ("P4004", "Vacuum Cleaner", "home", 149, 12, 4.4, "🧹", "Cordless stick vacuum, 40 minute runtime.", {"Runtime": "40min", "Type": "Cordless"}),
    ("P4005", "Bedsheet Set", "home", 35, 48, 4.2, "🛏️", "Queen size cotton bedsheet with 2 pillow covers.", {"Size": "Queen", "Material": "Cotton"}),
    ("P4006", "Cookware Set", "home", 119, 14, 4.3, "🍲", "10-piece non-stick cookware set.", {"Pieces": "10", "Material": "Aluminium"}),
    ("P4007", "Insulated Water Bottle", "home", 18, 200, 4.4, "🍶", "Keeps drinks cold 24h or hot 12h.", {"Capacity": "750ml", "Material": "Steel"}),
    ("P4008", "Wall Clock", "home", 28, 33, 4.0, "🕰️", "Silent quartz wall clock.", {"Diameter": "30cm"}),
    ("P4009", "Table Fan", "home", 45, 26, 4.1, "🌀", "3-speed oscillating table fan.", {"Power": "40W", "Speeds": "3"}),
    ("P4010", "Storage Boxes (3 pack)", "home", 29, 64, 4.2, "📦", "Foldable fabric storage boxes.", {"Pack": "3", "Material": "Fabric"}),
    ("P4011", "Electric Kettle", "home", 32, 38, 4.3, "🫖", "1.7L fast-boil kettle with auto shut-off.", {"Capacity": "1.7L", "Power": "2200W"}),
    ("P4012", "Indoor Plant", "home", 21, 40, 4.6, "🪴", "Low-maintenance plant in a ceramic pot.", {"Height": "40cm"}),
]


def seed_products() -> list[dict]:
    docs = []
    for product_id, title, category, price, qty, rating, image, description, specs in _PRODUCTS:
        discount = 10 + (int(product_id[1:]) % 5) * 7
        docs.append({
            "product_id": product_id,
            "title": title,
            "category": category,
            "price": price,
            "mrp": round(price / (1 - discount / 100)),
            "currency": "USD",
            "qty": qty,
            "rating": rating,
            "reviews": round(rating * 311) + int(product_id[-2:]) * 17,
            "image": image,
            "description": description,
            "specifications": specs,
        })
    return docs
